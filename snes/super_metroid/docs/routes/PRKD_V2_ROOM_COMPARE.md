# PRKD v2 vs PRKD v1 vs ShinyZeni #2 WR (`dbDYK6db_uo`, 40:36.63) & KPDR V11/TAS

- **PRKD v2 tape:** `recordings/speed_benchmarks/prkd_v2/prkd_v2_credits_clean` (**`54:50.15`** / `197,409f` Ceres→Ship across 202 rooms; `219,367f` power-on→credits, boot `8,542f`)
- **PRKD v1 baseline:** `recordings/speed_benchmarks/prkd_v1/prkd_v1_credits_clean` (`57:10.35` / `205,821f` Ceres→Ship; `227,780f` power-on→credits, boot `8,542f`)
- **PRKD v2 gain vs v1:** **`-8412f (-140.20s)`** Ceres→Ship (**`-8413f (-140.22s)`** power-on→credits)
- **WR #2 reference:** ShinyZeni `dbDYK6db_uo` (40:36.63 LiveSplit; `40:43.08` / `146,585f` entry-to-entry across 202 rooms, including door transitions)
- **Remaining gap vs WR #2:** **`+50824f (+847.07s)`** (`+14:07.07`)
- **KPDR V11 reference:** `recordings/speed_benchmarks/v11_wip/v11_r339_fast9_clean` (`v11_mainline.json`, 1:00:31 Ceres→Ship)

> **Timing method:** `PRKD` frames count settled-entry of room N to settled-entry of room N+1 (including the outgoing door transition). `WR#2 (e2e)` uses `vod_enter_s[N+1] - vod_enter_s[N]` from `dbDYK6db_uo/dataset/room_splits.json` so every room is apples-to-apples. `WR#2 RTA` is the raw AutoSplitter room-only time without doors.

## 1. Segment Summary (10 LiveSplit Splits)

| Segment | Rooms | PRKD v1 | PRKD v2 | Δ v2−v1 | WR #2 (e2e) | Gap vs WR #2 | Share of Gap |
|---|---:|---:|---:|---:|---:|---:|---:|
| `s01_bombs` | 27 | 6:30.23 | 5:50.93 (`21,056f`) | -2358f (-39.30s) | 5:13.42 (`18,805f`) | +2251f (+37.52s) | 4.4% |
| `s02_alpha_pb` | 17 | 4:48.40 | 3:57.72 (`14,263f`) | -3041f (-50.68s) | 3:22.35 (`12,141f`) | +2122f (+35.37s) | 4.2% |
| `s03_gravity` | 19 | 6:54.05 | 6:53.47 (`24,808f`) | -35f (-0.58s) | 4:56.00 (`17,760f`) | +7048f (+117.47s) | 13.9% |
| `s04_wave` | 41 | 8:06.73 | 8:10.77 (`29,446f`) | +242f (+4.03s) | 5:50.48 (`21,029f`) | +8417f (+140.28s) | 16.6% |
| `s05_ridley` | 17 | 4:35.63 | 4:35.53 (`16,532f`) | -6f (-0.10s) | 3:10.67 (`11,440f`) | +5092f (+84.87s) | 10.0% |
| `s06_kraid_varia` | 22 | 7:31.93 | 7:13.22 (`25,993f`) | -1123f (-18.72s) | 4:38.30 (`16,698f`) | +9295f (+154.92s) | 18.3% |
| `s07_draygon` | 20 | 5:25.28 | 4:49.05 (`17,343f`) | -2174f (-36.23s) | 3:18.10 (`11,886f`) | +5457f (+90.95s) | 10.7% |
| `s08_g4` | 20 | 4:39.90 | 4:32.32 (`16,339f`) | -455f (-7.58s) | 3:14.23 (`11,654f`) | +4685f (+78.08s) | 9.2% |
| `s09_big_boy` | 8 | 1:50.80 | 1:56.47 (`6,988f`) | +340f (+5.67s) | 1:23.02 (`4,981f`) | +2007f (+33.45s) | 3.9% |
| `s10_ship` | 11 | 6:47.38 | 6:50.68 (`24,641f`) | +198f (+3.30s) | 5:36.52 (`20,191f`) | +4450f (+74.17s) | 8.8% |
| **Total** | **202** | **57:10.35** | **54:50.15** (`197,409f`) | **-8412f (-140.20s)** | **40:43.08** (`146,585f`) | **+50824f (+847.07s)** | **100.0%** |

## 2. Top 40 Biggest Room Losses of PRKD v2 vs WR #2 (Next Work Priority Hit-List)

| Rank | Row | Segment | Room | PRKD v2 | Δ v2−v1 | WR #2 (e2e) | Loss vs WR #2 | Best V11/TAS | PRKD v2 Skill / Note |
|---:|---:|---|---|---:|---:|---:|---:|---:|---|
| 1 | R53 | `s03_gravity` | Phantoon's Room (`0xCD13→0xCC6F`) | 7961f | +590f | 3852f | **+4109f** (+68.5s) | `5311f` (r140) | `wrecked_ship.phantoon_search` |
| 2 | R122 | `s06_kraid_varia` | Ridley's Room (`0xB32E→0xB37A`) | 7037f | +136f | 3864f | **+3173f** (+52.9s) | `407f` (r274) | `play_prkd_ridley` |
| 3 | R195 | `s10_ship` | Mother Brain Room (`0xDD58→0xDE4D`) | 16690f | +141f | 14667f | **+2023f** (+33.7s) | `13799f` (r331+332) | `play_prkd_mother_brain_full` — V11 r331+332 has Plasma Beam (PRKD has Spazer) |
| 4 | R191 | `s09_big_boy` | Big Boy Room (`0xDCB1→0xDCFF`) | 3119f | +61f | 1527f | **+1592f** (+26.5s) | `3191f` (r322..323) | `play_big_boy_searched` |
| 5 | R94 | `s04_wave` | Rising Tide (`0xAFA3→0xACB3`) | 2144f | +491f | 616f | **+1528f** (+25.5s) | `963f` (r87) | `play_rising_tide_to_bubble` |
| 6 | R172 | `s08_g4` | Mt. Everest (`0xD0B9→0xD104`) | 1958f | -219f | 472f | **+1486f** (+24.8s) | — | `play_prkd_everest_to_red_fish` |
| 7 | R163 | `s07_draygon` | Draygon's Room (`0xDA60→0xD78F`) | 4389f | -152f | 2978f | **+1411f** (+23.5s) | `3746f` (r210) | `play_draygon_prkd_shinespark` — V11 draygon_clean exits to SJ room; PRKD exits back to Precious |
| 8 | R119 | `s05_ridley` | Metal Pirates Room (`0xB62B→0xB482`) | 2069f | 0f | 915f | **+1154f** (+19.2s) | `1013f` (r267..268) | `play_metal_pirates_from_door` |
| 9 | R178 | `s08_g4` | Landing Site (`0x91F8→0x92FD`) | 1599f | +4f | 461f | **+1138f** (+19.0s) | `1600f` (r307) | `play_prkd_landing_site_gunship_refill` — V11 Gunship refill |
| 10 | R165 | `s08_g4` | Colosseum (`0xD72A→0xD913`) | 1590f | -3f | 507f | **+1083f** (+18.1s) | `2309f` (r215) | `play_prkd_colosseum_return` |
| 11 | R140 | `s06_kraid_varia` | Baby Kraid Room (`0xA521→0xA56B`) | 1390f | -58f | 372f | **+1018f** (+17.0s) | `1709f` (r71) | `play_baby_kraid_to_eye_clean` |
| 12 | R82 | `s04_wave` | Hi Jump Energy Tank Room (`0xAA41→0xA7DE`) | 1490f | 0f | 488f | **+1002f** (+16.7s) | — | `play_hj_shaft_to_business_fast` — bundled in V11 r84 |
| 13 | R153 | `s07_draygon` | Fish Tank (`0xD017→0xD0B9`) | 1319f | +259f | 326f | **+993f** (+16.6s) | — | `play_prkd_fish_tank_to_everest` |
| 14 | R192 | `s10_ship` | Seaweed Room (`0xDCFF→0xDDC4`) | 1140f | -35f | 307f | **+833f** (+13.9s) | `259f` (r326) | `play_seaweed_to_eye_after_skip` — V11 r326 is direct (259f); with Recharge r324+325+326 = 1,132f |
| 15 | R74 | `s04_wave` | Below Spazer (`0xA408→0xCF54`) | 1409f | -1f | 582f | **+827f** (+13.8s) | `407f` (r162) | `play_spazer_top_to_west` — V11 enters from lower west floor (skipped Spazer); PRKD drops from Spazer |
| 16 | R27 | `s01_bombs` | Bomb Torizo Room (`0x9804→0x9879`) | 2946f | +39f | 2129f | **+817f** (+13.6s) | `2946f` (r31+32) | `source-prefix` |
| 17 | R158 | `s07_draygon` | Botwoon's Room (`0xD95E→0xD7E4`) | 1897f | -206f | 1080f | **+817f** (+13.6s) | `3090f` (r205) | `play_botwoon_stocked` |
| 18 | R100 | `s04_wave` | Bat Cave (`0xB07A→0xACB3`) | 1361f | +162f | 547f | **+814f** (+13.6s) | `2524f` (r99) | `play_prkd_bat_cave_return_ridley_stock` |
| 19 | R114 | `s05_ridley` | Pillar Room (`0xB457→0xB4AD`) | 1197f | +19f | 406f | **+791f** (+13.2s) | `885f` (r260) | `play_prkd_pillar_room` |
| 20 | R199 | `s10_ship` | Tourian Escape Room 4 (`0xDEDE→0x96BA`) | 1881f | -61f | 1149f | **+732f** (+12.2s) | `1204f` (r336) | `escape.room4_tas` |
| 21 | R123 | `s06_kraid_varia` | Lower Norfair Farming Room (`0xB37A→0xB482`) | 1224f | +213f | 575f | **+649f** (+10.8s) | `708f` (r275) | `play_prkd_ln_farming_return` |
| 22 | R127 | `s06_kraid_varia` | Red Kihunter Shaft (`0xB585→0xB6EE`) | 1728f | -37f | 1084f | **+644f** (+10.7s) | `1803f` (r279) | `play_prkd_red_kihunter_return` |
| 23 | R57 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCA52`) | 1546f | +288f | 918f | **+628f** (+10.5s) | `1462f` (r142) | `play_prkd_west_super_to_attic` |
| 24 | R110 | `s05_ridley` | Lava Dive Room (`0xAF14→0xAF3F`) | 1236f | 0f | 629f | **+607f** (+10.1s) | `960f` (r247) | `play_prkd_lava_dive` |
| 25 | R131 | `s06_kraid_varia` | Single Chamber (`0xAD5E→0xACB3`) | 1451f | +15f | 869f | **+582f** (+9.7s) | `1362f` (r283) | `play_prkd_single_chamber_return` — V11 r283 LN escape return (has SJ) |
| 26 | R86 | `s04_wave` | Ice Beam Snake Room (`0xA8B9→0xA890`) | 910f | +97f | 360f | **+550f** (+9.2s) | `848f` (r114..115) | `play_ice_snake_to_ice_fast` — V11 r114..115 (848f for Snake+Ice pickup) |
| 27 | R117 | `s05_ridley` | Red Kihunter Shaft (`0xB585→0xB5D5`) | 1681f | +45f | 1141f | **+540f** (+9.0s) | `1620f` (r263..265) | `play_prkd_red_kihunter` |
| 28 | R198 | `s10_ship` | Tourian Escape Room 3 (`0xDEA7→0xDEDE`) | 1080f | +234f | 542f | **+538f** (+9.0s) | `440f` (r335) | `escape.room3_tas` |
| 29 | R73 | `s04_wave` | Spazer Room (`0xA447→0xA408`) | 1167f | -56f | 683f | **+484f** (+8.1s) | — | `play_prkd_spazer_collect_return` |
| 30 | R52 | `s03_gravity` | Basement (`0xCC6F→0xCD13`) | 1023f | +2f | 554f | **+469f** (+7.8s) | `1024f` (r139) | `play_ws_basement_stocked_arrival` |
| 31 | R35 | `s02_alpha_pb` | Early Supers Room (`0x9BC8→0x9AD9`) | 1574f | -28f | 1110f | **+464f** (+7.7s) | — | `play_supers_only_to_main_shaft` — V11 takes Bridge Missile |
| 32 | R142 | `s06_kraid_varia` | Kraid Room (`0xA59F→0xA6E2`) | 1807f | -1323f | 1395f | **+412f** (+6.9s) | `1796f` (r73) | `play_prkd_kraid_to_varia` — V11 kraid.adaptive_kill (needs Supers for quick-kill) |
| 33 | R130 | `s06_kraid_varia` | Three Musketeers' Room (`0xB656→0xAD5E`) | 1369f | +59f | 958f | **+411f** (+6.8s) | `1283f` (r282) | `play_prkd_three_musketeers_return` |
| 34 | R109 | `s05_ridley` | Kronic Boost Room (`0xAE74→0xAF14`) | 918f | -196f | 510f | **+408f** (+6.8s) | `881f` (r246) | `play_prkd_kronic_boost_high_bomb` |
| 35 | R154 | `s07_draygon` | Mt. Everest (`0xD0B9→0xD1A3`) | 862f | -130f | 455f | **+407f** (+6.8s) | `1243f` (r201) | `play_prkd_everest_from_fish_tank` |
| 36 | R59 | `s03_gravity` | West Ocean (`0x93FE→0x9461`) | 1349f | +75f | 944f | **+405f** (+6.8s) | `992f` (r144) | `play_ocean_to_pancakes` |
| 37 | R51 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCC6F`) | 1209f | 0f | 805f | **+404f** (+6.7s) | `1205f` (r138) | `play_ws_main_to_basement` |
| 38 | R20 | `s01_bombs` | Construction Zone (`0x9F11→0x9E9F`) | 746f | 0f | 343f | **+403f** (+6.7s) | `746f` (r22..24) | `source-prefix` |
| 39 | R58 | `s03_gravity` | Attic (`0xCA52→0x93FE`) | 1322f | -555f | 929f | **+393f** (+6.5s) | `1862f` (r143) | `play_prkd_attic_to_ocean` |
| 40 | R70 | `s04_wave` | Red Tower (`0xA253→0xA3DD`) | 1147f | -24f | 763f | **+384f** (+6.4s) | `1714f` (r156..160) | `play_prkd_red_tower_to_skree` |

Top 40 rooms account for **`+37,123f` (`+10:18.72`, 73.0% of the remaining gap to WR #2)**.

## 3. KPDR V11 / TAS Upgrades Ported in PRKD v2 vs Remaining Port Candidates

| PRKD Row(s) | Room(s) | PRKD v1 | PRKD v2 | Realized Δ | V11 / TAS | Status / Notes |
|---|---|---:|---:|---:|---:|---|
| R0–33 | Opening (Ceres → Early Supers prefix) | 36,046f | 33,250f | **-2,796f** (-46.6s) | 33,250f | **DONE in v2** — V11/TAS Climb Return, Parlor→Flyway, Bomb Torizo, Parlor Alcatraz |
| R37 | Dachora Room | 1,270f | 955f | **-315f** (-5.2s) | 955f | **DONE in v2** — `brinstar.dachora_to_big_pink_fast` (+20 HP) |
| R38 | Big Pink (Missile + Charge Beam) | 4,406f | 2,198f | **-2,208f** (-36.8s) | 1,770f | **DONE in v2** — `play_dachora_entry_missile_charge_fast` (0 dmg, `-2,208f`!) |
| R45 | Caterpillar → Red Brinstar Elevator | 1,360f | 1,221f | **-139f** (-2.3s) | 1,221f | **DONE in v2** — `play_caterpillar_to_elevator_searched` (skips Cacatac farm via R40 Supers) |
| R58 | Wrecked Ship Attic | 1,877f | 1,322f | **-555f** (-9.2s) | 1,322f | **DONE in v2** — cascade from R40/R53 Supers (`-555f`) |
| R62 | Bowling Alley → Gravity | 2,786f | 2,538f | **-248f** (-4.1s) | 2,597f | **DONE in v2** — `+52f` off WR #2 (`-248f` vs v1) |
| R72 | Below Spazer → Spazer | 1,291f | 863f | **-428f** (-7.1s) | 863f | **DONE in v2** — reactive `play_prkd_below_spazer_to_spazer` (`-428f`) |
| R83 | Business Center → Ice Gate | 495f | 403f | **-92f** (-1.5s) | 403f | **DONE in v2** — cascade skips Zeela farm (**3f faster than WR #2!**) |
| R136 | Business Center → Warehouse | 1,054f | 981f | **-73f** (-1.2s) | 813f | **DONE in v2** — `norfair.business_super_to_warehouse_search` (`-73f`) |
| R142 | Kraid Room → Varia | 3,130f | 1,807f | **-1,323f** (-22.1s) | 1,796f | **DONE in v2** — 4-Super quick-kill (`1,807f`, `-1,323f` vs v1!) |
| R145–147 | Kraid Return TAS (Eye→Baby→Kihunter) | 3,004f | 1,108f | **-1,896f** (-31.6s) | 1,164f | **DONE in v2** — all 3 TAS skills (`1,108f`, `-1,896f` vs v1, 15f off WR #2!) |
| R154–173 | Maridia + Botwoon + Draygon + Red Fish | 20,519f | 19,561f | **-958f** (-16.0s) | — | **DONE in v2** — low-HP Everest, Botwoon `-206f`, Draygon `-152f`, Everest Return `-219f`, Red Fish `-246f` |
| R53 | Phantoon's Room | 7,371f | 7,961f | **+590f** (+9.8s) | 5,311f | **NEXT (v2.1)** — faster 2-round / fast-pattern Phantoon (`+5,049f` vs WR #2) |
| R94 | Rising Tide → Bubble Mountain | 1,653f | 2,144f | **+491f** (+8.2s) | 963f | **NEXT (v2.1)** — adapt Bubble climb with Gravity+HJ (no-HJ skill & 4010M TAS mismatched) |
| R149 | Warehouse Entrance → Boyon Gate | 490f | 488f | **-2f** (-0.0s) | 330f | **NEXT (v2.1)** — no-SJ beam/TAS climb (`warehouse_return` needs SJ) |
| R196–202 | Tourian Escape 1–4 + Climb + Parlor + Ship | 5,656f | 5,748f | **+92f** (+1.5s) | 4,295f | **NEXT (v2.1)** — hybrid no-SJ `DEA7`/`DEDE` TAS run + wall-jump shafts (`~1,270f` left) |

## 4. Complete 202-Room Comparison (PRKD v1 vs PRKD v2 vs WR #2 `dbDYK6db_uo` vs Best V11/TAS)

| Row | Seg | Room (`from→to`) | PRKD v1 | PRKD v2 | Δ v2−v1 | WR #2 (e2e) | WR #2 RTA | Gap vs WR #2 | V11 / TAS | PRKD v2 Skill | Notes |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| 1 | `s01_bombs` | Ceres Elevator Room (`0xDF45→0xDF8D`) | 412f | 412f | 0f | 449f | 289f | -37f | 412f (r2) | `source-prefix` |  |
| 2 | `s01_bombs` | Falling Tile Room (`0xDF8D→0xDFD7`) | 301f | 301f | 0f | 304f | 139f | -3f | — | `source-prefix` | bundled in V11 r3 (3,709f for R2-R8) |
| 3 | `s01_bombs` | Magnet Stairs Room (`0xDFD7→0xE021`) | 377f | 377f | 0f | 365f | 206f | +12f | — | `source-prefix` | bundled in V11 r3 |
| 4 | `s01_bombs` | Dead Scientist Room (`0xE021→0xE06B`) | 279f | 279f | 0f | 276f | 116f | +3f | — | `source-prefix` | bundled in V11 r3 |
| 5 | `s01_bombs` | 58 Escape (`0xE06B→0xE0B5`) | 340f | 340f | 0f | 338f | 109f | +2f | — | `source-prefix` | bundled in V11 r3 |
| 6 | `s01_bombs` | Ceres Ridley's Room (`0xE0B5→0xE06B`) | 1839f | 1839f | 0f | 1771f | 1613f | +68f | — | `source-prefix` | bundled in V11 r3 |
| 7 | `s01_bombs` | 58 Escape (`0xE06B→0xE021`) | 292f | 292f | 0f | 268f | 105f | +24f | — | `source-prefix` | bundled in V11 r3 |
| 8 | `s01_bombs` | Dead Scientist Room (`0xE021→0xDFD7`) | 281f | 281f | 0f | 278f | 112f | +3f | — | `source-prefix` | bundled in V11 r3 |
| 9 | `s01_bombs` | Magnet Stairs Room (`0xDFD7→0xDF8D`) | 467f | 467f | 0f | 387f | 212f | +80f | 467f (r10) | `source-prefix` |  |
| 10 | `s01_bombs` | Falling Tile Room (`0xDF8D→0xDF45`) | 337f | 337f | 0f | 274f | 144f | +63f | 337f (r11) | `source-prefix` |  |
| 11 | `s01_bombs` | Ceres Elevator Room (`0xDF45→0x91F8`) | 2586f | 2586f | 0f | 2399f | 279f | +187f | 2586f (r12) | `source-prefix` |  |
| 12 | `s01_bombs` | Landing Site (`0x91F8→0x92FD`) | 1069f | 1069f | 0f | 1089f | 917f | -20f | 1069f (r13) | `source-prefix` |  |
| 13 | `s01_bombs` | Parlor and Alcatraz (`0x92FD→0x96BA`) | 868f | 868f | 0f | 638f | 474f | +230f | 868f (r14) | `source-prefix` |  |
| 14 | `s01_bombs` | Climb (`0x96BA→0x975C`) | 449f | 449f | 0f | 393f | 230f | +56f | 449f (r15) | `source-prefix` |  |
| 15 | `s01_bombs` | Pit Room (`0x975C→0x97B5`) | 474f | 474f | 0f | 545f | 345f | -71f | 474f (r16) | `source-prefix` |  |
| 16 | `s01_bombs` | Blue Brinstar Elevator Room (`0x97B5→0x9E9F`) | 287f | 287f | 0f | 243f | 77f | +44f | 287f (r17) | `source-prefix` |  |
| 17 | `s01_bombs` | Morph Ball Room (`0x9E9F→0x9F11`) | 1657f | 1657f | 0f | 1478f | 1319f | +179f | 1657f (r18) | `source-prefix` |  |
| 18 | `s01_bombs` | Construction Zone (`0x9F11→0xA107`) | 360f | 360f | 0f | 388f | 239f | -28f | 360f (r20) | `source-prefix` |  |
| 19 | `s01_bombs` | First Missile Room (`0xA107→0x9F11`) | 657f | 657f | 0f | 645f | 485f | +12f | 657f (r21) | `source-prefix` |  |
| 20 | `s01_bombs` | Construction Zone (`0x9F11→0x9E9F`) | 746f | 746f | 0f | 343f | 166f | **+403f** | 746f (r22..24) | `source-prefix` |  |
| 21 | `s01_bombs` | Morph Ball Room (`0x9E9F→0x97B5`) | 800f | 800f | 0f | 755f | 611f | +45f | 800f (r25) | `source-prefix` |  |
| 22 | `s01_bombs` | Blue Brinstar Elevator Room (`0x97B5→0x975C`) | 372f | 372f | 0f | 366f | 151f | +6f | — | `source-prefix` | bundled in V11 r26..28 (1,686f vs 3,281f = -1,595f) |
| 23 | `s01_bombs` | Pit Room (`0x975C→0x96BA`) | 909f | 542f | **-367f** | 499f | 316f | +43f | — | `source-prefix` | bundled in V11 r26..28 (1,686f vs 3,281f = -1,595f) |
| 24 | `s01_bombs` | Climb (`0x96BA→0x92FD`) | 2000f | 772f | **-1228f** | 980f | 811f | -208f | 1686f (r26..28) | `source-prefix` | V11 TAS climb return r26..28 (1,686f for R22-R24 vs 3,281f) |
| 25 | `s01_bombs` | Parlor and Alcatraz (`0x92FD→0x9879`) | 1863f | 1041f | **-822f** | 792f | 634f | +249f | 1041f (r29) | `source-prefix` | V11 parlor_climb_to_flyway |
| 26 | `s01_bombs` | Flyway (`0x9879→0x9804`) | 485f | 505f | +20f | 413f | 198f | +92f | 505f (r30) | `source-prefix` |  |
| 27 | `s01_bombs` | Bomb Torizo Room (`0x9804→0x9879`) | 2907f | 2946f | +39f | 2129f | 1916f | **+817f** | 2946f (r31+32) | `source-prefix` |  |
| 28 | `s02_alpha_pb` | Flyway (`0x9879→0x92FD`) | 362f | 362f | 0f | 358f | 175f | +4f | 362f (r33) | `source-prefix` |  |
| 29 | `s02_alpha_pb` | Parlor and Alcatraz (`0x92FD→0x990D`) | 1130f | 692f | **-438f** | 643f | 474f | +49f | 692f (r34) | `source-prefix` | V11 parlor_alcatraz_beam |
| 30 | `s02_alpha_pb` | Terminator Room (`0x990D→0x99BD`) | 1060f | 1060f | 0f | 915f | 728f | +145f | 1060f (r35) | `source-prefix` |  |
| 31 | `s02_alpha_pb` | Green Pirates Shaft (`0x99BD→0x9969`) | 670f | 670f | 0f | 591f | 430f | +79f | — | `source-prefix` | bundled in V11 r36..38 (1,538f vs 1,538f) |
| 32 | `s02_alpha_pb` | Lower Mushrooms (`0x9969→0x9938`) | 457f | 457f | 0f | 450f | 250f | +7f | — | `source-prefix` | bundled in V11 r36..38 |
| 33 | `s02_alpha_pb` | Green Brinstar Elevator Room (`0x9938→0x9AD9`) | 411f | 411f | 0f | 331f | 76f | +80f | 1538f (r36..38) | `source-prefix` | V11 r36..38 (1,538f for R31-R33) |
| 34 | `s02_alpha_pb` | Green Brinstar Main Shaft (`0x9AD9→0x9BC8`) | 1029f | 1029f | 0f | 873f | 673f | +156f | — | `play_main_shaft_to_early_supers` | V11 r39 bundles Early Supers + Bridge Missile |
| 35 | `s02_alpha_pb` | Early Supers Room (`0x9BC8→0x9AD9`) | 1602f | 1574f | -28f | 1110f | 909f | **+464f** | — | `play_supers_only_to_main_shaft` | V11 takes Bridge Missile |
| 36 | `s02_alpha_pb` | Green Brinstar Main Shaft (`0x9AD9→0x9CB3`) | 499f | 501f | +2f | 408f | 178f | +93f | — | `play_main_shaft_to_dachora_with_super` | V11 r39 bundles Main Shaft -> Dachora |
| 37 | `s02_alpha_pb` | Dachora Room (`0x9CB3→0x9D19`) | 1270f | 955f | **-315f** | 937f | 739f | +18f | 955f (r40) | `brinstar.dachora_to_big_pink_fast` |  |
| 38 | `s02_alpha_pb` | Big Pink (`0x9D19→0x9E52`) | 4406f | 2198f | **-2208f** | 1963f | 1771f | +235f | 1770f (r41..47) | `play_dachora_entry_missile_charge_fast` | V11 charge_fast (1,770f; skips Big Pink Missile, PRKD needs +Missile) |
| 39 | `s02_alpha_pb` | Green Hill Zone (`0x9E52→0x9FBA`) | 1075f | 1012f | -63f | 781f | 615f | +231f | — | `play_ghz_to_noob_clean` |  |
| 40 | `s02_alpha_pb` | Noob Bridge (`0x9FBA→0xA253`) | 795f | 805f | +10f | 600f | 378f | +205f | — | `play_noob_drops_search` |  |
| 41 | `s02_alpha_pb` | Red Tower (`0xA253→0xA2F7`) | 617f | 616f | -1f | 607f | 430f | +9f | — | `play_prkd_red_ascent` | PRKD climbs Red Tower with no HJ/Speed (V11 r127 has HJ/Speed) |
| 42 | `s02_alpha_pb` | Hellway (`0xA2F7→0xA322`) | 506f | 506f | 0f | 403f | 228f | +103f | 396f (r128) | `play_hellway_east_search` | V11 r128 uses Speed Booster (PRKD has no Speed yet) |
| 43 | `s02_alpha_pb` | Caterpillar Room (`0xA322→0xA3AE`) | 435f | 435f | 0f | 346f | 177f | +89f | 496f (r129) | `play_caterpillar_descent` | V11 moonfall |
| 44 | `s02_alpha_pb` | Alpha Power Bomb Room (`0xA3AE→0xA322`) | 980f | 980f | 0f | 825f | 641f | +155f | 964f (r130+131) | `play_alpha_pb_collect_and_return` | V11 alpha_pb collect+return |
| 45 | `s03_gravity` | Caterpillar Room (`0xA322→0x962A`) | 1360f | 1221f | **-139f** | 1120f | 968f | +101f | 1045f (r132) | `play_caterpillar_to_elevator_searched` | V11 r132 has no Cacatac Super farm |
| 46 | `s03_gravity` | Red Brinstar Elevator Room (`0x962A→0x948C`) | 390f | 416f | +26f | 441f | 283f | -25f | 391f (r133) | `play_elevator_to_kihunter_bombed` |  |
| 47 | `s03_gravity` | Crateria Kihunter Room (`0x948C→0x95FF`) | 638f | 624f | -14f | 600f | 444f | +24f | — | `play_prkd_kihunter_to_moat` | V11 r134..136 shinesparks across Moat/Ocean (PRKD has no Speed yet) |
| 48 | `s03_gravity` | The Moat (`0x95FF→0x93FE`) | 848f | 848f | 0f | 835f | 572f | +13f | — | `play_prkd_moat_to_west_ocean` | PRKD CWJ Moat Missile (no Speed) |
| 49 | `s03_gravity` | West Ocean (`0x93FE→0xCA08`) | 831f | 832f | +1f | 796f | 583f | +36f | — | `play_west_ocean_floor_run` | PRKD West Ocean floor run (no Speed) |
| 50 | `s03_gravity` | Wrecked Ship Entrance (`0xCA08→0xCAF6`) | 407f | 407f | 0f | 362f | 179f | +45f | 397f (r137) | `play_ws_entrance_to_main` |  |
| 51 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCC6F`) | 1209f | 1209f | 0f | 805f | 646f | **+404f** | 1205f (r138) | `play_ws_main_to_basement` |  |
| 52 | `s03_gravity` | Basement (`0xCC6F→0xCD13`) | 1021f | 1023f | +2f | 554f | 347f | **+469f** | 1024f (r139) | `play_ws_basement_stocked_arrival` |  |
| 53 | `s03_gravity` | Phantoon's Room (`0xCD13→0xCC6F`) | 7371f | 7961f | +590f | 3852f | 3641f | **+4109f** | 5311f (r140) | `wrecked_ship.phantoon_search` |  |
| 54 | `s03_gravity` | Basement (`0xCC6F→0xCAF6`) | 600f | 597f | -3f | 497f | 309f | +100f | 601f (r141) | `play_basement_to_main` |  |
| 55 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCDA8`) | 567f | 556f | -11f | 425f | 260f | +131f | — | `play_prkd_main_to_west_super` |  |
| 56 | `s03_gravity` | Wrecked Ship West Super Room (`0xCDA8→0xCAF6`) | 791f | 770f | -21f | 710f | 519f | +60f | — | `play_prkd_west_super` |  |
| 57 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCA52`) | 1258f | 1546f | +288f | 918f | 762f | **+628f** | 1462f (r142) | `play_prkd_west_super_to_attic` |  |
| 58 | `s03_gravity` | Attic (`0xCA52→0x93FE`) | 1877f | 1322f | **-555f** | 929f | 628f | **+393f** | 1862f (r143) | `play_prkd_attic_to_ocean` |  |
| 59 | `s03_gravity` | West Ocean (`0x93FE→0x9461`) | 1274f | 1349f | +75f | 944f | 767f | **+405f** | 992f (r144) | `play_ocean_to_pancakes` |  |
| 60 | `s03_gravity` | Pancakes and Wavers Room (`0x9461→0x968F`) | 377f | 360f | -17f | 301f | 141f | +59f | 366f (r145) | `play_pancakes_to_geemer` |  |
| 61 | `s03_gravity` | Homing Geemer Room (`0x968F→0xC98E`) | 282f | 271f | -11f | 276f | 42f | -5f | 283f (r146) | `play_geemer_to_bowling` |  |
| 62 | `s03_gravity` | Bowling Alley (`0xC98E→0xCE40`) | 2786f | 2538f | **-248f** | 2486f | 2335f | +52f | 2597f (r147) | `play_prkd_bowling_to_gravity` |  |
| 63 | `s03_gravity` | Gravity Suit Room (`0xCE40→0x93FE`) | 956f | 958f | +2f | 909f | 638f | +49f | 949f (r148+149) | `play_prkd_gravity_to_ocean` |  |
| 64 | `s04_wave` | West Ocean (`0x93FE→0x95FF`) | 615f | 617f | +2f | 574f | 414f | +43f | 580f (r150) | `play_west_ocean_to_moat` |  |
| 65 | `s04_wave` | The Moat (`0x95FF→0x948C`) | 382f | 434f | +52f | 337f | 163f | +97f | 425f (r151) | `play_moat_to_kihunter` |  |
| 66 | `s04_wave` | Crateria Kihunter Room (`0x948C→0x962A`) | 781f | 816f | +35f | 509f | 318f | **+307f** | 632f (r152) | `play_prkd_kihunter_to_elevator` |  |
| 67 | `s04_wave` | Red Brinstar Elevator Room (`0x962A→0xA322`) | 371f | 386f | +15f | 323f | 92f | +63f | 381f (r153) | `play_elevator_to_caterpillar` |  |
| 68 | `s04_wave` | Caterpillar Room (`0xA322→0xA2F7`) | 937f | 945f | +8f | 823f | 667f | +122f | 925f (r154) | `play_caterpillar_to_hellway` |  |
| 69 | `s04_wave` | Hellway (`0xA2F7→0xA253`) | 533f | 507f | -26f | 352f | 177f | +155f | 558f (r155) | `play_hellway_to_red_tower_search` |  |
| 70 | `s04_wave` | Red Tower (`0xA253→0xA3DD`) | 1171f | 1147f | -24f | 763f | 605f | **+384f** | 1714f (r156..160) | `play_prkd_red_tower_to_skree` |  |
| 71 | `s04_wave` | Skree Boost Room (`0xA3DD→0xA408`) | 360f | 360f | 0f | 319f | 152f | +41f | 496f (r161) | `play_prkd_skree_to_below_spazer` |  |
| 72 | `s04_wave` | Below Spazer (`0xA408→0xA447`) | 1291f | 863f | **-428f** | 501f | 350f | **+362f** | — | `play_prkd_below_spazer_to_spazer` |  |
| 73 | `s04_wave` | Spazer Room (`0xA447→0xA408`) | 1223f | 1167f | -56f | 683f | 520f | **+484f** | — | `play_prkd_spazer_collect_return` |  |
| 74 | `s04_wave` | Below Spazer (`0xA408→0xCF54`) | 1410f | 1409f | -1f | 582f | 423f | **+827f** | 407f (r162) | `play_spazer_top_to_west` | V11 enters from lower west floor (skipped Spazer); PRKD drops from Spazer |
| 75 | `s04_wave` | West Maridia Tube Tunnel (`0xCF54→0xCEFB`) | 213f | 219f | +6f | 215f | 47f | +4f | 213f (r163) | `play_west_to_glass` |  |
| 76 | `s04_wave` | Maridia Tube (`0xCEFB→0xCF80`) | 491f | 516f | +25f | 412f | 241f | +104f | — | `play_prkd_tube_break_east` |  |
| 77 | `s04_wave` | Boyon Gate Hall (`0xCF80→0xA6A1`) | 264f | 263f | -1f | 247f | 41f | +16f | 881f (r235) | `play_east_to_warehouse` |  |
| 78 | `s04_wave` | Warehouse Entrance (`0xA6A1→0xA7DE`) | 381f | 382f | +1f | 280f | 77f | +102f | 383f (r236) | `play_warehouse_down_to_business` |  |
| 79 | `s04_wave` | Business Center (`0xA7DE→0xAA41`) | 970f | 1013f | +43f | 891f | 695f | +122f | — | `play_business_to_hj_shaft_fast` | V11 r84 bundles Business->HJ->Cathedral (4,446f) |
| 80 | `s04_wave` | Hi Jump Energy Tank Room (`0xAA41→0xA9E5`) | 710f | 695f | -15f | 886f | 706f | -191f | — | `play_hj_shaft_to_hj_room_fast` | bundled in V11 r84 |
| 81 | `s04_wave` | Hi Jump Boots Room (`0xA9E5→0xAA41`) | 918f | 897f | -21f | 753f | 577f | +144f | — | `play_prkd_hj_room_to_shaft` | bundled in V11 r84 |
| 82 | `s04_wave` | Hi Jump Energy Tank Room (`0xAA41→0xA7DE`) | 1490f | 1490f | 0f | 488f | 321f | **+1002f** | — | `play_hj_shaft_to_business_fast` | bundled in V11 r84 |
| 83 | `s04_wave` | Business Center (`0xA7DE→0xA815`) | 495f | 403f | -92f | 406f | 202f | -3f | 458f (r111) | `play_prkd_business_to_ice_gate` |  |
| 84 | `s04_wave` | Ice Beam Gate Room (`0xA815→0xA75D`) | 439f | 442f | +3f | 375f | 216f | +67f | 395f (r112) | `play_prkd_ice_gate_to_acid` |  |
| 85 | `s04_wave` | Ice Beam Trippers Room (`0xA75D→0xA8B9`) | 880f | 719f | **-161f** | 344f | 174f | **+375f** | 652f (r113) | `play_ice_acid_to_snake` |  |
| 86 | `s04_wave` | Ice Beam Snake Room (`0xA8B9→0xA890`) | 813f | 910f | +97f | 360f | 198f | **+550f** | 848f (r114..115) | `play_ice_snake_to_ice_fast` | V11 r114..115 (848f for Snake+Ice pickup) |
| 87 | `s04_wave` | Ice Beam Room (`0xA890→0xA8B9`) | 219f | 219f | 0f | 666f | 497f | -447f | — | `play_ice_to_snake_fast` | bundled in V11 r116..119 (1,419f for R87-R90 vs PRKD 1,459f) |
| 88 | `s04_wave` | Ice Beam Snake Room (`0xA8B9→0xA75D`) | 411f | 411f | 0f | 387f | 229f | +24f | — | `play_ice_snake_to_acid_fast` | bundled in V11 r116..119 |
| 89 | `s04_wave` | Ice Beam Trippers Room (`0xA75D→0xA815`) | 495f | 495f | 0f | 336f | 150f | +159f | — | `play_ice_acid_to_gate_mockball` | bundled in V11 r116..119 |
| 90 | `s04_wave` | Ice Beam Gate Room (`0xA815→0xA7DE`) | 334f | 334f | 0f | 372f | 208f | -38f | 1419f (r116..119) | `play_ice_gate_run_to_business` | V11 r116..119 (1,419f for R87-R90 vs PRKD 1,459f) |
| 91 | `s04_wave` | Business Center (`0xA7DE→0xA7B3`) | 316f | 316f | 0f | 240f | 61f | +76f | 4446f (r84) | `play_business_ice_lip_to_cathedral` |  |
| 92 | `s04_wave` | Cathedral Entrance (`0xA7B3→0xA788`) | 567f | 567f | 0f | 459f | 291f | +108f | 570f (r85) | `norfair.cathedral_entrance_fast` |  |
| 93 | `s04_wave` | Cathedral (`0xA788→0xAFA3`) | 588f | 657f | +69f | 528f | 325f | +129f | 674f (r86) | `norfair.cathedral_fast` |  |
| 94 | `s04_wave` | Rising Tide (`0xAFA3→0xACB3`) | 1653f | 2144f | +491f | 616f | 443f | **+1528f** | 963f (r87) | `play_rising_tide_to_bubble` |  |
| 95 | `s04_wave` | Bubble Mountain (`0xACB3→0xB07A`) | 630f | 637f | +7f | 721f | 561f | -84f | 609f (r88..93) | `play_prkd_bubble_to_bat_cave` |  |
| 96 | `s04_wave` | Bat Cave (`0xB07A→0xACF0`) | 435f | 653f | +218f | 375f | 188f | +278f | 423f (r94..95) | `norfair.bat_cave_to_speed_fast` |  |
| 97 | `s04_wave` | Speed Booster Hall (`0xACF0→0xAD1B`) | 996f | 1028f | +32f | 759f | 575f | +269f | 1716f (r96) | `norfair.speed_hall_to_speed_room` | V11 r96 (1,716f for Hall+Speed pickup vs PRKD R97+R98 = 2,095f) |
| 98 | `s04_wave` | Speed Booster Room (`0xAD1B→0xACF0`) | 1099f | 1078f | -21f | 726f | 514f | **+352f** | — | `play_speed_pickup_to_hall` | bundled in V11 r96 (collect) + r97..98 (exit) |
| 99 | `s04_wave` | Speed Booster Hall (`0xACF0→0xB07A`) | 621f | 624f | +3f | 539f | 338f | +85f | 964f (r97..98) | `play_speed_hall_to_bat_cave` | V11 r97..98 (964f for Speed exit+Hall return) |
| 100 | `s04_wave` | Bat Cave (`0xB07A→0xACB3`) | 1199f | 1361f | +162f | 547f | 382f | **+814f** | 2524f (r99) | `play_prkd_bat_cave_return_ridley_stock` |  |
| 101 | `s04_wave` | Bubble Mountain (`0xACB3→0xAD5E`) | 322f | 354f | +32f | 312f | 114f | +42f | 313f (r100) | `norfair.bubble_to_single_searched` |  |
| 102 | `s04_wave` | Single Chamber (`0xAD5E→0xADAD`) | 468f | 470f | +2f | 392f | 176f | +78f | 464f (r101) | `norfair.single_to_double_searched` |  |
| 103 | `s04_wave` | Double Chamber (`0xADAD→0xADDE`) | 966f | 771f | **-195f** | 931f | 761f | -160f | 1576f (r102..103) | `play_double_chamber_to_wave_skip_pack` | V11 r102..103 includes Wave pickup (1,576f vs PRKD R103+R104 = 1,488f) |
| 104 | `s04_wave` | Wave Beam Room (`0xADDE→0xADAD`) | 747f | 727f | -20f | 700f | 509f | +27f | 259f (r104) | `play_wave_pickup_to_double_chamber` | V11 r104 exit only (259f; pickup in r102..103) |
| 105 | `s05_ridley` | Double Chamber (`0xADAD→0xAD5E`) | 657f | 607f | -50f | 483f | 272f | +124f | 559f (r105) | `norfair.double_to_single_searched` |  |
| 106 | `s05_ridley` | Single Chamber (`0xAD5E→0xAE07`) | 400f | 388f | -12f | 374f | 174f | +14f | — | `play_single_chamber_to_spiky` |  |
| 107 | `s05_ridley` | Spiky Platforms Tunnel (`0xAE07→0xAE32`) | 546f | 592f | +46f | 654f | 484f | -62f | — | `play_spiky_platforms_to_volcano` |  |
| 108 | `s05_ridley` | Volcano Room (`0xAE32→0xAE74`) | 700f | 717f | +17f | 624f | 449f | +93f | — | `play_volcano_to_kronic` |  |
| 109 | `s05_ridley` | Kronic Boost Room (`0xAE74→0xAF14`) | 1114f | 918f | **-196f** | 510f | 347f | **+408f** | 881f (r246) | `play_prkd_kronic_boost_high_bomb` |  |
| 110 | `s05_ridley` | Lava Dive Room (`0xAF14→0xAF3F`) | 1236f | 1236f | 0f | 629f | 412f | **+607f** | 960f (r247) | `play_prkd_lava_dive` |  |
| 111 | `s05_ridley` | Lower Norfair Elevator (`0xAF3F→0xB236`) | 430f | 430f | 0f | 305f | 79f | +125f | 418f (r248) | `norfair.ln_elevator_down` |  |
| 112 | `s05_ridley` | Main Hall (`0xB236→0xB3A5`) | 1110f | 1110f | 0f | 896f | 710f | +214f | — | `play_prkd_main_hall_east` |  |
| 113 | `s05_ridley` | Fast Pillars Setup Room (`0xB3A5→0xB457`) | 623f | 624f | +1f | 532f | 375f | +92f | 229f (r259) | `play_prkd_fast_pillars_setup` |  |
| 114 | `s05_ridley` | Pillar Room (`0xB457→0xB4AD`) | 1178f | 1197f | +19f | 406f | 214f | **+791f** | 885f (r260) | `play_prkd_pillar_room` |  |
| 115 | `s05_ridley` | The Worst Room In The Game (`0xB4AD→0xB4E5`) | 1023f | 1075f | +52f | 888f | 647f | +187f | 850f (r261) | `play_prkd_worst_room` |  |
| 116 | `s05_ridley` | Amphitheatre (`0xB4E5→0xB585`) | 1187f | 1210f | +23f | 921f | 727f | +289f | 1224f (r262) | `play_prkd_amphitheatre` |  |
| 117 | `s05_ridley` | Red Kihunter Shaft (`0xB585→0xB5D5`) | 1636f | 1681f | +45f | 1141f | 955f | **+540f** | 1620f (r263..265) | `play_prkd_red_kihunter` |  |
| 118 | `s05_ridley` | Wasteland (`0xB5D5→0xB62B`) | 1376f | 1376f | 0f | 1038f | 867f | **+338f** | 1787f (r266) | `play_prkd_wasteland` |  |
| 119 | `s05_ridley` | Metal Pirates Room (`0xB62B→0xB482`) | 2069f | 2069f | 0f | 915f | 753f | **+1154f** | 1013f (r267..268) | `play_metal_pirates_from_door` |  |
| 120 | `s05_ridley` | Plowerhouse Room (`0xB482→0xB37A`) | 545f | 542f | -3f | 322f | 153f | +220f | 487f (r269) | `play_prkd_plowerhouse` |  |
| 121 | `s05_ridley` | Lower Norfair Farming Room (`0xB37A→0xB32E`) | 708f | 760f | +52f | 802f | 494f | -42f | 974f (r270) | `play_prkd_farming_to_ridley` |  |
| 122 | `s06_kraid_varia` | Ridley's Room (`0xB32E→0xB37A`) | 6901f | 7037f | +136f | 3864f | 3647f | **+3173f** | 407f (r274) | `play_prkd_ridley` |  |
| 123 | `s06_kraid_varia` | Lower Norfair Farming Room (`0xB37A→0xB482`) | 1011f | 1224f | +213f | 575f | 412f | **+649f** | 708f (r275) | `play_prkd_ln_farming_return` |  |
| 124 | `s06_kraid_varia` | Plowerhouse Room (`0xB482→0xB62B`) | 684f | 684f | 0f | 370f | 200f | **+314f** | 707f (r276) | `play_prkd_plowerhouse_return` |  |
| 125 | `s06_kraid_varia` | Metal Pirates Room (`0xB62B→0xB5D5`) | 433f | 415f | -18f | 335f | 138f | +80f | 477f (r277) | `play_prkd_metal_pirates_return` |  |
| 126 | `s06_kraid_varia` | Wasteland (`0xB5D5→0xB585`) | 1266f | 1362f | +96f | 980f | 813f | **+382f** | 1602f (r278) | `play_prkd_wasteland_return` |  |
| 127 | `s06_kraid_varia` | Red Kihunter Shaft (`0xB585→0xB6EE`) | 1765f | 1728f | -37f | 1084f | 906f | **+644f** | 1803f (r279) | `play_prkd_red_kihunter_return` |  |
| 128 | `s06_kraid_varia` | Lower Norfair Fireflea Room (`0xB6EE→0xB510`) | 721f | 761f | +40f | 554f | 390f | +207f | 1067f (r280) | `play_prkd_fireflea_return` |  |
| 129 | `s06_kraid_varia` | Lower Norfair Spring Ball Maze (`0xB510→0xB656`) | 450f | 463f | +13f | 379f | 183f | +84f | 678f (r281) | `play_prkd_spring_ball_maze_return` |  |
| 130 | `s06_kraid_varia` | Three Musketeers' Room (`0xB656→0xAD5E`) | 1310f | 1369f | +59f | 958f | 729f | **+411f** | 1283f (r282) | `play_prkd_three_musketeers_return` |  |
| 131 | `s06_kraid_varia` | Single Chamber (`0xAD5E→0xACB3`) | 1436f | 1451f | +15f | 869f | 679f | **+582f** | 1362f (r283) | `play_prkd_single_chamber_return` | V11 r283 LN escape return (has SJ) |
| 132 | `s06_kraid_varia` | Bubble Mountain (`0xACB3→0xAF72`) | 915f | 814f | **-101f** | 624f | 458f | +190f | 1052f (r107) | `play_prkd_bubble_direct_to_farm` |  |
| 133 | `s06_kraid_varia` | Upper Norfair Farming Room (`0xAF72→0xB106`) | 314f | 314f | 0f | 271f | 99f | +43f | 306f (r287) | `play_un_farm_to_frog_speedway` |  |
| 134 | `s06_kraid_varia` | Frog Speedway (`0xB106→0xB167`) | 419f | 420f | +1f | 372f | 216f | +48f | 419f (r288) | `play_frog_speedway_return` |  |
| 135 | `s06_kraid_varia` | Frog Savestation (`0xB167→0xA7DE`) | 281f | 281f | 0f | 214f | 43f | +67f | 281f (r289) | `play_frog_save_return` |  |
| 136 | `s06_kraid_varia` | Business Center (`0xA7DE→0xA6A1`) | 1054f | 981f | -73f | 901f | 697f | +80f | 813f (r120) | `norfair.business_super_to_warehouse_search` | V11 r120 business_super_to_warehouse_search (no SJ!) |
| 137 | `s06_kraid_varia` | Warehouse Entrance (`0xA6A1→0xA471`) | 772f | 771f | -1f | 545f | 380f | +226f | 798f (r61..68) | `play_prkd_warehouse_to_zeela` |  |
| 138 | `s06_kraid_varia` | Warehouse Zeela Room (`0xA471→0xA4DA`) | 815f | 815f | 0f | 455f | 295f | **+360f** | 1109f (r69) | `play_prkd_zeela_to_kihunter` |  |
| 139 | `s06_kraid_varia` | Warehouse Kihunter Room (`0xA4DA→0xA521`) | 721f | 623f | -98f | 423f | 209f | +200f | 723f (r70) | `play_prkd_kihunter_to_baby_kraid` |  |
| 140 | `s06_kraid_varia` | Baby Kraid Room (`0xA521→0xA56B`) | 1448f | 1390f | -58f | 372f | 213f | **+1018f** | 1709f (r71) | `play_baby_kraid_to_eye_clean` |  |
| 141 | `s06_kraid_varia` | Kraid Eye Door Room (`0xA56B→0xA59F`) | 446f | 459f | +13f | 336f | 175f | +123f | 450f (r72) | `play_eye_to_kraid_searched` |  |
| 142 | `s06_kraid_varia` | Kraid Room (`0xA59F→0xA6E2`) | 3130f | 1807f | **-1323f** | 1395f | 1237f | **+412f** | 1796f (r73) | `play_prkd_kraid_to_varia` | V11 kraid.adaptive_kill (needs Supers for quick-kill) |
| 143 | `s06_kraid_varia` | Varia Suit Room (`0xA6E2→0xA59F`) | 824f | 824f | 0f | 822f | 656f | +2f | 829f (r74+75) | `play_prkd_varia_collect_and_return` | V11 varia_collect + varia_to_kraid |
| 144 | `s07_draygon` | Kraid Room (`0xA59F→0xA56B`) | 293f | 293f | 0f | 289f | 125f | +4f | 304f (r76) | `kraid.kraid_to_eye_searched` |  |
| 145 | `s07_draygon` | Kraid Eye Door Room (`0xA56B→0xA521`) | 808f | 335f | **-473f** | 315f | 146f | +20f | 340f (r77) | `kraid.eye_to_baby_tas` | V11 TAS follow: kraid.eye_to_baby_tas |
| 146 | `s07_draygon` | Baby Kraid Room (`0xA521→0xA4DA`) | 1271f | 444f | **-827f** | 438f | 217f | +6f | 509f (r78) | `kraid.baby_kraid_return_tas` | V11 TAS follow: kraid.baby_kraid_return_tas |
| 147 | `s07_draygon` | Warehouse Kihunter Room (`0xA4DA→0xA471`) | 925f | 329f | **-596f** | 340f | 185f | -11f | 315f (r79) | `kraid.kihunter_return_tas` | V11 TAS follow: kraid.kihunter_return_tas |
| 148 | `s07_draygon` | Warehouse Zeela Room (`0xA471→0xA6A1`) | 594f | 594f | 0f | 434f | 281f | +160f | 606f (r82) | `play_prkd_zeela_return` |  |
| 149 | `s07_draygon` | Warehouse Entrance (`0xA6A1→0xCF80`) | 490f | 488f | -2f | 350f | 181f | +138f | 330f (r291) | `play_prkd_warehouse_east_to_boyon` | V11 red_tower.warehouse_return |
| 150 | `s07_draygon` | Boyon Gate Hall (`0xCF80→0xCEFB`) | 244f | 244f | 0f | 209f | 42f | +35f | 208f (r292) | `red_tower.boyon_return` |  |
| 151 | `s07_draygon` | Maridia Tube (`0xCEFB→0xCFC9`) | 581f | 581f | 0f | 334f | 91f | +247f | 864f (r164..199) | `play_prkd_broken_tube_to_main_street` | V11 tube_direct breaks glass too; PRKD glass already broken |
| 152 | `s07_draygon` | Main Street (`0xCFC9→0xD017`) | 455f | 453f | -2f | 361f | 163f | +92f | — | `play_prkd_main_street_to_fish_tank` |  |
| 153 | `s07_draygon` | Fish Tank (`0xD017→0xD0B9`) | 1060f | 1319f | +259f | 326f | 137f | **+993f** | — | `play_prkd_fish_tank_to_everest` |  |
| 154 | `s07_draygon` | Mt. Everest (`0xD0B9→0xD1A3`) | 992f | 862f | **-130f** | 455f | 288f | **+407f** | 1243f (r201) | `play_prkd_everest_from_fish_tank` |  |
| 155 | `s07_draygon` | Crab Shaft (`0xD1A3→0xD5A7`) | 525f | 500f | -25f | 367f | 182f | +133f | 699f (r202) | `play_prkd_crab_shaft` |  |
| 156 | `s07_draygon` | Aqueduct (`0xD5A7→0xD617`) | 938f | 912f | -26f | 576f | 427f | **+336f** | 905f (r203) | `play_prkd_aqueduct_walljump` |  |
| 157 | `s07_draygon` | Botwoon Hallway (`0xD617→0xD95E`) | 712f | 710f | -2f | 562f | 352f | +148f | 713f (r204) | `play_botwoon_hallway_direct` |  |
| 158 | `s07_draygon` | Botwoon's Room (`0xD95E→0xD7E4`) | 2103f | 1897f | **-206f** | 1080f | 856f | **+817f** | 3090f (r205) | `play_botwoon_stocked` |  |
| 159 | `s07_draygon` | Botwoon Energy Tank Room (`0xD7E4→0xD913`) | 1145f | 1196f | +51f | 1155f | 953f | +41f | — | `play_botwoon_etank_to_halfie` | bundled in V11 r206..208 (2,184f vs PRKD R159-R161 = 2,136f) |
| 160 | `s07_draygon` | Halfie Climb Room (`0xD913→0xD72A`) | 352f | 361f | +9f | 343f | 164f | +18f | — | `play_halfie_charge_to_colosseum` | bundled in V11 r206..208 |
| 161 | `s07_draygon` | Colosseum (`0xD72A→0xD78F`) | 639f | 613f | -26f | 519f | 350f | +94f | 2184f (r206..208) | `play_colosseum_spark_to_precious` | V11 r206..208 (2,184f for R159-R161 vs PRKD 2,136f) |
| 162 | `s07_draygon` | The Precious Room (`0xD78F→0xDA60`) | 849f | 823f | -26f | 455f | 225f | **+368f** | 848f (r209) | `maridia.precious_direct` |  |
| 163 | `s07_draygon` | Draygon's Room (`0xDA60→0xD78F`) | 4541f | 4389f | **-152f** | 2978f | 2760f | **+1411f** | 3746f (r210) | `play_draygon_prkd_shinespark` | V11 draygon_clean exits to SJ room; PRKD exits back to Precious |
| 164 | `s08_g4` | The Precious Room (`0xD78F→0xD72A`) | 325f | 325f | 0f | 336f | 156f | -11f | 354f (r214) | `play_prkd_precious_return` |  |
| 165 | `s08_g4` | Colosseum (`0xD72A→0xD913`) | 1593f | 1590f | -3f | 507f | 331f | **+1083f** | 2309f (r215) | `play_prkd_colosseum_return` |  |
| 166 | `s08_g4` | Halfie Climb Room (`0xD913→0xD7E4`) | 335f | 330f | -5f | 340f | 163f | -10f | — | `play_prkd_halfie_to_botwoon_etank` |  |
| 167 | `s08_g4` | Botwoon Energy Tank Room (`0xD7E4→0xD95E`) | 543f | 542f | -1f | 365f | 200f | +177f | — | `play_prkd_botwoon_etank_return` |  |
| 168 | `s08_g4` | Botwoon's Room (`0xD95E→0xD617`) | 354f | 354f | 0f | 253f | 79f | +101f | — | `play_prkd_botwoon_room_return` |  |
| 169 | `s08_g4` | Botwoon Hallway (`0xD617→0xD5A7`) | 480f | 486f | +6f | 444f | 270f | +42f | — | `play_prkd_botwoon_hallway_return` |  |
| 170 | `s08_g4` | Aqueduct (`0xD5A7→0xD1A3`) | 583f | 597f | +14f | 396f | 224f | +201f | — | `play_prkd_aqueduct_return` |  |
| 171 | `s08_g4` | Crab Shaft (`0xD1A3→0xD0B9`) | 407f | 436f | +29f | 380f | 173f | +56f | — | `play_prkd_crab_shaft_return` |  |
| 172 | `s08_g4` | Mt. Everest (`0xD0B9→0xD104`) | 2177f | 1958f | **-219f** | 472f | 305f | **+1486f** | — | `play_prkd_everest_to_red_fish` |  |
| 173 | `s08_g4` | Red Fish Room (`0xD104→0xA322`) | 926f | 680f | **-246f** | 655f | 421f | +25f | — | `play_prkd_red_fish_to_caterpillar` |  |
| 174 | `s08_g4` | Caterpillar Room (`0xA322→0x962A`) | 920f | 924f | +4f | 842f | 699f | +82f | 1093f (r303) | `play_prkd_caterpillar_from_red_fish` | V11 r303 has SJ (PRKD enters from Red Fish) |
| 175 | `s08_g4` | Red Brinstar Elevator Room (`0x962A→0x948C`) | 342f | 351f | +9f | 315f | 150f | +36f | 399f (r304) | `play_elevator_to_kihunter_bombed` |  |
| 176 | `s08_g4` | Crateria Kihunter Room (`0x948C→0x95D4`) | 540f | 507f | -33f | 387f | 235f | +120f | 700f (r305) | `play_prkd_crateria_kihunter_return` |  |
| 177 | `s08_g4` | Crateria Tube (`0x95D4→0x91F8`) | 306f | 293f | -13f | 269f | 25f | +24f | 296f (r306) | `tourian.crateria_tube_return` |  |
| 178 | `s08_g4` | Landing Site (`0x91F8→0x92FD`) | 1595f | 1599f | +4f | 461f | 233f | **+1138f** | 1600f (r307) | `play_prkd_landing_site_gunship_refill` | V11 Gunship refill |
| 179 | `s08_g4` | Parlor and Alcatraz (`0x92FD→0x990D`) | 680f | 680f | 0f | 472f | 310f | +208f | 716f (r308) | `play_prkd_parlor_to_terminator` |  |
| 180 | `s08_g4` | Terminator Room (`0x990D→0x99BD`) | 415f | 415f | 0f | 370f | 191f | +45f | 425f (r309) | `tourian.terminator_to_green_pirates` |  |
| 181 | `s08_g4` | Green Pirates Shaft (`0x99BD→0xA5ED`) | 647f | 647f | 0f | 706f | 552f | -59f | 647f (r310) | `tourian.green_pirates_fast` |  |
| 182 | `s08_g4` | Statues Hallway (`0xA5ED→0xA66A`) | 392f | 392f | 0f | 406f | 189f | -14f | 392f (r311) | `tourian.statues_hallway_sprint` |  |
| 183 | `s08_g4` | Statues Room (`0xA66A→0xDAAE`) | 3234f | 3233f | -1f | 3278f | 3070f | -45f | 3234f (r312) | `tourian.statues_room_to_tourian` |  |
| 184 | `s09_big_boy` | Tourian First Room (`0xDAAE→0xDAE1`) | 887f | 887f | 0f | 755f | 598f | +132f | 887f (r313..315) | `tourian.first_room_direct` |  |
| 185 | `s09_big_boy` | Metroid Room 1 (`0xDAE1→0xDB31`) | 521f | 519f | -2f | 630f | 470f | -111f | — | `play_metroid_room_1_searched` | bundled in V11 r316..319 (2,128f vs PRKD R185-R188 = 2,064f) |
| 186 | `s09_big_boy` | Metroid Room 2 (`0xDB31→0xDB7D`) | 411f | 517f | +106f | 379f | 208f | +138f | — | `play_metroid_room_2_searched` | bundled in V11 r316..319 |
| 187 | `s09_big_boy` | Metroid Room 3 (`0xDB7D→0xDBCD`) | 636f | 634f | -2f | 561f | 400f | +73f | — | `play_metroid_room_3_searched` | bundled in V11 r316..319 |
| 188 | `s09_big_boy` | Metroid Room 4 (`0xDBCD→0xDC19`) | 496f | 557f | +61f | 582f | 372f | -25f | 2128f (r316..319) | `play_metroid_room_4_searched` | V11 r316..319 (2,128f for R185-R188 vs PRKD 2,064f) |
| 189 | `s09_big_boy` | Tourian Hopper Room (`0xDC19→0xDC65`) | 368f | 476f | +108f | 273f | 108f | +203f | 303f (r320) | `play_hopper_room_searched` |  |
| 190 | `s09_big_boy` | Dust Torizo Room (`0xDC65→0xDCB1`) | 271f | 279f | +8f | 274f | 101f | +5f | 271f (r321) | `play_dust_torizo_searched` |  |
| 191 | `s09_big_boy` | Big Boy Room (`0xDCB1→0xDCFF`) | 3058f | 3119f | +61f | 1527f | 1319f | **+1592f** | 3191f (r322..323) | `play_big_boy_searched` |  |
| 192 | `s10_ship` | Seaweed Room (`0xDCFF→0xDDC4`) | 1175f | 1140f | -35f | 307f | 115f | **+833f** | 259f (r326) | `play_seaweed_to_eye_after_skip` | V11 r326 is direct (259f); with Recharge r324+325+326 = 1,132f |
| 193 | `s10_ship` | Tourian Eye Door Room (`0xDDC4→0xDDF3`) | 618f | 618f | 0f | 581f | 422f | +37f | 573f (r327) | `play_eye_door_searched` |  |
| 194 | `s10_ship` | Rinka Shaft (`0xDDF3→0xDD58`) | 445f | 445f | 0f | 294f | 116f | +151f | 406f (r328..330) | `tourian.rinka_shaft_direct` |  |
| 195 | `s10_ship` | Mother Brain Room (`0xDD58→0xDE4D`) | 16549f | 16690f | +141f | 14667f | 14503f | **+2023f** | 13799f (r331+332) | `play_prkd_mother_brain_full` | V11 r331+332 has Plasma Beam (PRKD has Spazer) |
| 196 | `s10_ship` | Tourian Escape Room 1 (`0xDE4D→0xDE7A`) | 293f | 274f | -19f | 305f | 130f | -31f | 293f (r333) | `escape.room1_tas` |  |
| 197 | `s10_ship` | Tourian Escape Room 2 (`0xDE7A→0xDEA7`) | 334f | 261f | -73f | 270f | 96f | -9f | 257f (r334) | `escape.room2_tas` |  |
| 198 | `s10_ship` | Tourian Escape Room 3 (`0xDEA7→0xDEDE`) | 846f | 1080f | +234f | 542f | 368f | **+538f** | 440f (r335) | `escape.room3_tas` |  |
| 199 | `s10_ship` | Tourian Escape Room 4 (`0xDEDE→0x96BA`) | 1942f | 1881f | -61f | 1149f | 960f | **+732f** | 1204f (r336) | `escape.room4_tas` |  |
| 200 | `s10_ship` | Climb (`0x96BA→0x92FD`) | 580f | 581f | +1f | 483f | 318f | +98f | 498f (r337) | `escape.climb_spark` | V11 escape.climb_spark |
| 201 | `s10_ship` | Parlor and Alcatraz (`0x92FD→0x91F8`) | 726f | 721f | -5f | 703f | 546f | +18f | 728f (r338) | `escape.parlor_beam` |  |
| 202 | `s10_ship` | Landing Site (`0x91F8→Ship`) | 935f | 950f | +15f | 890f | 892f | +60f | 875f (r339) | `play_ship_launch_searched` |  |
