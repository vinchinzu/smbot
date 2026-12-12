# PRKD v4 vs PRKD v3 vs ShinyZeni #2 WR (`dbDYK6db_uo`, 40:36.63) & KPDR V11/TAS

- **PRKD v4 tape:** `recordings/speed_benchmarks/prkd_v4/prkd_v4_opus_sub50_clean` (**`49:57.93`** / `179,876f` Ceres→Ship across 202 rooms; `201,835f` power-on→credits, boot `8,542f`)
- **PRKD v3 baseline:** `recordings/speed_benchmarks/prkd_v3/prkd_v3_credits_clean` (`53:19.15` / `191,949f` Ceres→Ship; `213,908f` power-on→credits, boot `8,542f`)
- **PRKD v4 gain vs v3:** **`-12073f (-201.22s)`** Ceres→Ship (**`-12073f (-201.22s)`** power-on→credits)
- **WR #2 reference:** ShinyZeni `dbDYK6db_uo` (40:36.63 LiveSplit; `40:43.08` / `146,585f` entry-to-entry across 202 rooms, including door transitions)
- **Remaining gap vs WR #2:** **`+33291f (+554.85s)`** (`+9:14.85`)
- **KPDR V11 reference:** `recordings/speed_benchmarks/v11_wip/v11_r339_fast9_clean` (`v11_mainline.json`, 1:00:31 Ceres→Ship)

> **Timing method:** `PRKD` frames count settled-entry of room N to settled-entry of room N+1 (including the outgoing door transition). `WR#2 (e2e)` uses `vod_enter_s[N+1] - vod_enter_s[N]` from `dbDYK6db_uo/dataset/room_splits.json` so every room is apples-to-apples. `WR#2 RTA` is the raw AutoSplitter room-only time without doors.

## 1. Segment Summary (10 LiveSplit Splits)

| Segment | Rooms | PRKD v3 | PRKD v4 | Δ v4−v3 | WR #2 (e2e) | Gap vs WR #2 | Share of Gap |
|---|---:|---:|---:|---:|---:|---:|---:|
| `s01_bombs` | 27 | 5:50.93 | 5:10.82 (`18,649f`) | -2407f (-40.12s) | 5:13.42 (`18,805f`) | -156f (-2.60s) | -0.5% |
| `s02_alpha_pb` | 17 | 3:56.65 | 3:45.72 (`13,543f`) | -656f (-10.93s) | 3:22.35 (`12,141f`) | +1402f (+23.37s) | 4.2% |
| `s03_gravity` | 19 | 6:15.82 | 6:10.35 (`22,221f`) | -328f (-5.47s) | 4:56.00 (`17,760f`) | +4461f (+74.35s) | 13.4% |
| `s04_wave` | 41 | 8:02.72 | 7:21.72 (`26,503f`) | -2460f (-41.00s) | 5:50.48 (`21,029f`) | +5474f (+91.23s) | 16.4% |
| `s05_ridley` | 17 | 4:38.47 | 3:58.35 (`14,301f`) | -2407f (-40.12s) | 3:10.67 (`11,440f`) | +2861f (+47.68s) | 8.6% |
| `s06_kraid_varia` | 22 | 7:12.62 | 6:12.10 (`22,326f`) | -3631f (-60.52s) | 4:38.30 (`16,698f`) | +5628f (+93.80s) | 16.9% |
| `s07_draygon` | 20 | 4:37.97 | 4:50.42 (`17,425f`) | +747f (+12.45s) | 3:18.10 (`11,886f`) | +5539f (+92.32s) | 16.6% |
| `s08_g4` | 20 | 4:27.55 | 4:14.07 (`15,244f`) | -809f (-13.48s) | 3:14.23 (`11,654f`) | +3590f (+59.83s) | 10.8% |
| `s09_big_boy` | 8 | 1:44.03 | 1:45.50 (`6,330f`) | +88f (+1.47s) | 1:23.02 (`4,981f`) | +1349f (+22.48s) | 4.1% |
| `s10_ship` | 11 | 6:32.40 | 6:28.90 (`23,334f`) | -210f (-3.50s) | 5:36.52 (`20,191f`) | +3143f (+52.38s) | 9.4% |
| **Total** | **202** | **53:19.15** | **49:57.93** (`179,876f`) | **-12073f (-201.22s)** | **40:43.08** (`146,585f`) | **+33291f (+554.85s)** | **100.0%** |

## 2. Top 40 Biggest Room Losses of PRKD v4 vs WR #2 (Next Work Priority Hit-List)

| Rank | Row | Window | Segment | Room | PRKD v4 | Δ v4−v3 | WR #2 (e2e) | Loss vs WR #2 | Best V11/TAS | PRKD v4 Skill / Note |
|---:|---:|---|---|---|---:|---:|---:|---:|---:|---|
| 1 | R53 | W2 | `s03_gravity` | Phantoon's Room (`0xCD13→0xCC6F`) | 5758f | -712f | 3852f | **+1906f** (+31.8s) | `5311f` (r140) | `wrecked_ship.phantoon_search` |
| 2 | R158 | W5 | `s07_draygon` | Botwoon's Room (`0xD95E→0xD7E4`) | 2524f | +487f | 1080f | **+1444f** (+24.1s) | `3090f` (r205) | `play_botwoon_stocked` |
| 3 | R195 | W6 | `s10_ship` | Mother Brain Room (`0xDD58→0xDE4D`) | 16098f | +180f | 14667f | **+1431f** (+23.9s) | `13799f` (r331+332) | `play_mother_brain_full_wide` — V11 r331+332 has Plasma Beam (PRKD has Spazer) |
| 4 | R122 | W3 | `s06_kraid_varia` | Ridley's Room (`0xB32E→0xB37A`) | 5143f | -1407f | 3864f | **+1279f** (+21.3s) | `407f` (r274) | `play_ridley_steer` |
| 5 | R178 | W6 | `s08_g4` | Landing Site (`0x91F8→0x92FD`) | 1601f | +2f | 461f | **+1140f** (+19.0s) | `1600f` (r307) | `play_prkd_landing_site_gunship_refill` — V11 Gunship refill |
| 6 | R191 | W6 | `s09_big_boy` | Big Boy Room (`0xDCB1→0xDCFF`) | 2578f | -3f | 1527f | **+1051f** (+17.5s) | `3191f` (r322..323) | `play_big_boy_fast_drain` |
| 7 | R163 | W5 | `s07_draygon` | Draygon's Room (`0xDA60→0xD78F`) | 3984f | +15f | 2978f | **+1006f** (+16.8s) | `3746f` (r210) | `play_draygon_to_precious` — V11 draygon_clean exits to SJ room; PRKD exits back to Precious |
| 8 | R82 | W3 | `s04_wave` | Hi Jump Energy Tank Room (`0xAA41→0xA7DE`) | 1490f | -33f | 488f | **+1002f** (+16.7s) | — | `play_hj_shaft_to_business_fast` — bundled in V11 r84 |
| 9 | R192 | W6 | `s10_ship` | Seaweed Room (`0xDCFF→0xDDC4`) | 1158f | +8f | 307f | **+851f** (+14.2s) | `259f` (r326) | `play_seaweed_to_eye_after_skip` — V11 r326 is direct (259f); with Recharge r324+325+326 = 1,132f |
| 10 | R100 | W3 | `s04_wave` | Bat Cave (`0xB07A→0xACB3`) | 1361f | 0f | 547f | **+814f** (+13.6s) | `2524f` (r99) | `play_prkd_bat_cave_return_ridley_stock` |
| 11 | R165 | W6 | `s08_g4` | Colosseum (`0xD72A→0xD913`) | 1305f | -288f | 507f | **+798f** (+13.3s) | `2309f` (r215) | `play_prkd_colosseum_return` |
| 12 | R127 | W4 | `s06_kraid_varia` | Red Kihunter Shaft (`0xB585→0xB6EE`) | 1723f | -26f | 1084f | **+639f** (+10.7s) | `1803f` (r279) | `play_prkd_red_kihunter_return` |
| 13 | R110 | W3 | `s05_ridley` | Lava Dive Room (`0xAF14→0xAF3F`) | 1238f | +2f | 629f | **+609f** (+10.2s) | `960f` (r247) | `play_prkd_lava_dive` |
| 14 | R172 | W6 | `s08_g4` | Mt. Everest (`0xD0B9→0xD104`) | 1081f | -564f | 472f | **+609f** (+10.2s) | — | `play_prkd_everest_to_red_fish` |
| 15 | R162 | W5 | `s07_draygon` | The Precious Room (`0xD78F→0xDA60`) | 1023f | +202f | 455f | **+568f** (+9.5s) | `848f` (r209) | `play_precious_room_keep_super` |
| 16 | R131 | W4 | `s06_kraid_varia` | Single Chamber (`0xAD5E→0xACB3`) | 1425f | -20f | 869f | **+556f** (+9.3s) | `1362f` (r283) | `play_prkd_single_chamber_return` — V11 r283 LN escape return (has SJ) |
| 17 | R126 | W4 | `s06_kraid_varia` | Wasteland (`0xB5D5→0xB585`) | 1535f | +150f | 980f | **+555f** (+9.2s) | `1602f` (r278) | `play_prkd_wasteland_return` |
| 18 | R154 | W5 | `s07_draygon` | Mt. Everest (`0xD0B9→0xD1A3`) | 996f | +127f | 455f | **+541f** (+9.0s) | `1243f` (r201) | `play_prkd_everest_from_fish_tank` |
| 19 | R117 | W3 | `s05_ridley` | Red Kihunter Shaft (`0xB585→0xB5D5`) | 1638f | -8f | 1141f | **+497f** (+8.3s) | `1620f` (r263..265) | `play_prkd_red_kihunter` |
| 20 | R52 | W2 | `s03_gravity` | Basement (`0xCC6F→0xCD13`) | 1024f | +1f | 554f | **+470f** (+7.8s) | `1024f` (r139) | `play_ws_basement_stocked_arrival` |
| 21 | R35 | W2 | `s02_alpha_pb` | Early Supers Room (`0x9BC8→0x9AD9`) | 1574f | 0f | 1110f | **+464f** (+7.7s) | — | `play_supers_only_to_main_shaft` — V11 takes Bridge Missile |
| 22 | R86 | W3 | `s04_wave` | Ice Beam Snake Room (`0xA8B9→0xA890`) | 821f | -76f | 360f | **+461f** (+7.7s) | `848f` (r114..115) | `play_ice_snake_to_ice_fast` — V11 r114..115 (848f for Snake+Ice pickup) |
| 23 | R142 | W4 | `s06_kraid_varia` | Kraid Room (`0xA59F→0xA6E2`) | 1854f | +40f | 1395f | **+459f** (+7.7s) | `1796f` (r73) | `play_prkd_kraid_to_varia` — V11 kraid.adaptive_kill (needs Supers for quick-kill) |
| 24 | R199 | W7 | `s10_ship` | Tourian Escape Room 4 (`0xDEDE→0x96BA`) | 1585f | -304f | 1149f | **+436f** (+7.3s) | `1204f` (r336) | `escape.room4_nosj` |
| 25 | R51 | W2 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCC6F`) | 1209f | 0f | 805f | **+404f** (+6.7s) | `1205f` (r138) | `play_ws_main_to_basement` |
| 26 | R70 | W3 | `s04_wave` | Red Tower (`0xA253→0xA3DD`) | 1164f | -35f | 763f | **+401f** (+6.7s) | `1714f` (r156..160) | `play_prkd_red_tower_to_skree` |
| 27 | R153 | W5 | `s07_draygon` | Fish Tank (`0xD017→0xD0B9`) | 719f | -189f | 326f | **+393f** (+6.5s) | — | `play_prkd_fish_tank_to_everest` |
| 28 | R96 | W3 | `s04_wave` | Bat Cave (`0xB07A→0xACF0`) | 748f | +175f | 375f | **+373f** (+6.2s) | `423f` (r94..95) | `norfair.bat_cave_to_speed_fast` |
| 29 | R156 | W5 | `s07_draygon` | Aqueduct (`0xD5A7→0xD617`) | 938f | +26f | 576f | **+362f** (+6.0s) | `905f` (r203) | `play_prkd_aqueduct_walljump` |
| 30 | R138 | W4 | `s06_kraid_varia` | Warehouse Zeela Room (`0xA471→0xA4DA`) | 815f | 0f | 455f | **+360f** (+6.0s) | `1109f` (r69) | `play_prkd_zeela_to_kihunter` |
| 31 | R58 | W3 | `s03_gravity` | Attic (`0xCA52→0x93FE`) | 1281f | +360f | 929f | **+352f** (+5.9s) | `1862f` (r143) | `play_prkd_attic_to_ocean` |
| 32 | R57 | W3 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCA52`) | 1258f | 0f | 918f | **+340f** (+5.7s) | `1462f` (r142) | `play_prkd_west_super_to_attic` |
| 33 | R118 | W3 | `s05_ridley` | Wasteland (`0xB5D5→0xB62B`) | 1376f | 0f | 1038f | **+338f** (+5.6s) | `1787f` (r266) | `play_prkd_wasteland` |
| 34 | R72 | W3 | `s04_wave` | Below Spazer (`0xA408→0xA447`) | 818f | 0f | 501f | **+317f** (+5.3s) | — | `play_prkd_below_spazer_to_spazer` |
| 35 | R132 | W4 | `s06_kraid_varia` | Bubble Mountain (`0xACB3→0xAF72`) | 935f | +15f | 624f | **+311f** (+5.2s) | `1052f` (r107) | `play_prkd_bubble_direct_to_farm` |
| 36 | R116 | W3 | `s05_ridley` | Amphitheatre (`0xB4E5→0xB585`) | 1225f | +20f | 921f | **+304f** (+5.1s) | `1224f` (r262) | `play_prkd_amphitheatre` |
| 37 | R59 | W3 | `s03_gravity` | West Ocean (`0x93FE→0x9461`) | 1215f | 0f | 944f | **+271f** (+4.5s) | `992f` (r144) | `play_ocean_to_pancakes` |
| 38 | R66 | W3 | `s04_wave` | Crateria Kihunter Room (`0x948C→0x962A`) | 753f | -58f | 509f | **+244f** (+4.1s) | `632f` (r152) | `play_prkd_kihunter_to_elevator` |
| 39 | R39 | W2 | `s02_alpha_pb` | Green Hill Zone (`0x9E52→0x9FBA`) | 1012f | 0f | 781f | **+231f** (+3.9s) | — | `play_ghz_to_noob_clean` |
| 40 | R137 | W4 | `s06_kraid_varia` | Warehouse Entrance (`0xA6A1→0xA471`) | 775f | +4f | 545f | **+230f** (+3.8s) | `798f` (r61..68) | `play_prkd_warehouse_to_zeela` |

Top 40 rooms account for **`+24,817f` (`+6:53.62`, 74.5% of the remaining gap to WR #2)**.

## 3. KPDR V11 / TAS Upgrades Ported in PRKD v4 vs Remaining Port Candidates

| PRKD Row(s) | Room(s) | PRKD v3 | PRKD v4 | Realized Δ | V11 / TAS | Status / Notes |
|---|---|---:|---:|---:|---:|---|
| R0–33 | Opening (Ceres → Early Supers prefix) | 33,250f | 30,351f | **-2,899f** (-48.3s) | 33,250f | **DONE in v4** — V11/TAS Climb Return, Parlor→Flyway, Bomb Torizo, Parlor Alcatraz |
| R37 | Dachora Room | 955f | 955f | 0f | 955f | **DONE in v4** — `brinstar.dachora_to_big_pink_fast` (+20 HP) |
| R38 | Big Pink (Missile + Charge Beam) | 2,198f | 2,177f | **-21f** (-0.3s) | 1,770f | **DONE in v4** — `play_dachora_entry_missile_charge_fast` (0 dmg, `-2,208f`!) |
| R45 | Caterpillar → Red Brinstar Elevator | 1,227f | 1,223f | **-4f** (-0.1s) | 1,221f | **DONE in v4** — `play_caterpillar_to_elevator_searched` (skips Cacatac farm via R40 Supers) |
| R58 | Wrecked Ship Attic | 921f | 1,281f | **+360f** (+6.0s) | 1,322f | **DONE in v4** — cascade from R40/R53 Supers (`-555f`) |
| R62 | Bowling Alley → Gravity | 2,546f | 2,561f | **+15f** (+0.2s) | 2,597f | **DONE in v4** — `+52f` off WR #2 (`-248f` vs v3) |
| R72 | Below Spazer → Spazer | 818f | 818f | 0f | 863f | **DONE in v4** — reactive `play_prkd_below_spazer_to_spazer` (`-428f`) |
| R83 | Business Center → Ice Gate | 403f | 606f | **+203f** (+3.4s) | 403f | **DONE in v4** — cascade skips Zeela farm (**3f faster than WR #2!**) |
| R136 | Business Center → Warehouse | 982f | 981f | **-1f** (-0.0s) | 813f | **DONE in v4** — `norfair.business_super_to_warehouse_search` (`-73f`) |
| R142 | Kraid Room → Varia | 1,814f | 1,854f | **+40f** (+0.7s) | 1,796f | **DONE in v4** — 4-Super quick-kill (`1,807f`, `-1,323f` vs v3!) |
| R145–147 | Kraid Return TAS (Eye→Baby→Kihunter) | 1,137f | 1,087f | **-50f** (-0.8s) | 1,164f | **DONE in v4** — all 3 TAS skills (`1,108f`, `-1,896f` vs v3, 15f off WR #2!) |
| R154–173 | Maridia + Botwoon + Draygon + Red Fish | 19,045f | 19,172f | **+127f** (+2.1s) | — | **DONE in v4** — low-HP Everest, Botwoon `-206f`, Draygon `-152f`, Everest Return `-219f`, Red Fish `-246f` |
| R53 | Phantoon's Room | 6,470f | 5,758f | **-712f** (-11.9s) | 5,311f | **NEXT (v4.1)** — faster 2-round / fast-pattern Phantoon (`+5,049f` vs WR #2) |
| R94 | Rising Tide → Bubble Mountain | 1,833f | 770f | **-1,063f** (-17.7s) | 963f | **NEXT (v4.1)** — adapt Bubble climb with Gravity+HJ (no-HJ skill & 4010M TAS mismatched) |
| R149 | Warehouse Entrance → Boyon Gate | 526f | 528f | **+2f** (+0.0s) | 330f | **NEXT (v4.1)** — no-SJ beam/TAS climb (`warehouse_return` needs SJ) |
| R196–202 | Tourian Escape 1–4 + Climb + Parlor + Ship | 5,413f | 5,015f | **-398f** (-6.6s) | 4,295f | **NEXT (v4.1)** — hybrid no-SJ `DEA7`/`DEDE` TAS run + wall-jump shafts (`~1,270f` left) |

## 4. Complete 202-Room Comparison (PRKD v3 vs PRKD v4 vs WR #2 `dbDYK6db_uo` vs Best V11/TAS)

| Row | Window | Seg | Room (`from→to`) | PRKD v3 | PRKD v4 | Δ v4−v3 | WR #2 (e2e) | WR #2 RTA | TAS (Sniq any%) | Gap vs WR #2 | V11 / TAS | PRKD v4 Skill | Notes |
|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 1 | W0 | `s01_bombs` | Ceres Elevator Room (`0xDF45→0xDF8D`) | 412f | 412f | 0f | 449f | 289f | 324f | -37f | 412f (r2) | `play_ceres_elevator_out` |  |
| 2 | W0 | `s01_bombs` | Falling Tile Room (`0xDF8D→0xDFD7`) | 301f | 285f | -16f | 304f | 139f | 282f | -19f | — | `play_ceres_falling_out` | bundled in V11 r3 (3,709f for R2-R8) |
| 3 | W0 | `s01_bombs` | Magnet Stairs Room (`0xDFD7→0xE021`) | 377f | 358f | -19f | 365f | 206f | 344f | -7f | — | `play_ceres_magnet_out` | bundled in V11 r3 |
| 4 | W0 | `s01_bombs` | Dead Scientist Room (`0xE021→0xE06B`) | 279f | 267f | -12f | 276f | 116f | 265f | -9f | — | `play_ceres_scientist_out` | bundled in V11 r3 |
| 5 | W0 | `s01_bombs` | 58 Escape (`0xE06B→0xE0B5`) | 340f | 325f | -15f | 338f | 109f | 256f | -13f | — | `play_ceres_flat_out` | bundled in V11 r3 |
| 6 | W0 | `s01_bombs` | Ceres Ridley's Room (`0xE0B5→0xE06B`) | 1839f | 1784f | -55f | 1771f | 1613f | 1842f | +13f | — | `play_ceres_ridley` | bundled in V11 r3 |
| 7 | W0 | `s01_bombs` | 58 Escape (`0xE06B→0xE021`) | 292f | 262f | -30f | 268f | 105f | 258f | -6f | — | `play_ceres_flat_return` | bundled in V11 r3 |
| 8 | W0 | `s01_bombs` | Dead Scientist Room (`0xE021→0xDFD7`) | 281f | 268f | -13f | 278f | 112f | 264f | -10f | — | `play_ceres_scientist_return` | bundled in V11 r3 |
| 9 | W0 | `s01_bombs` | Magnet Stairs Room (`0xDFD7→0xDF8D`) | 467f | 345f | **-122f** | 387f | 212f | 332f | -42f | 467f (r10) | `play_ceres_magnet_return` |  |
| 10 | W0 | `s01_bombs` | Falling Tile Room (`0xDF8D→0xDF45`) | 337f | 307f | -30f | 274f | 144f | 276f | +33f | 337f (r11) | `play_ceres_falling_return` |  |
| 11 | W0 | `s01_bombs` | Ceres Elevator Room (`0xDF45→0x91F8`) | 2586f | 2376f | **-210f** | 2399f | 279f | 2247f | -23f | 2586f (r12) | `play_ceres_elevator_return` |  |
| 12 | W1 | `s01_bombs` | Landing Site (`0x91F8→0x92FD`) | 1069f | 1069f | 0f | 1089f | 917f | 1130f | -20f | 1069f (r13) | `recordings/speed_benchmarks/prkd_v4/legs/r012_landing.npz` |  |
| 13 | W1 | `s01_bombs` | Parlor and Alcatraz (`0x92FD→0x96BA`) | 868f | 666f | **-202f** | 638f | 474f | 605f | +28f | 868f (r14) | `recordings/speed_benchmarks/prkd_v4/legs/r013_parlor.npz` |  |
| 14 | W1 | `s01_bombs` | Climb (`0x96BA→0x975C`) | 449f | 413f | -36f | 393f | 230f | 389f | +20f | 449f (r15) | `recordings/speed_benchmarks/prkd_v4/legs/r014_climb.npz` |  |
| 15 | W1 | `s01_bombs` | Pit Room (`0x975C→0x97B5`) | 474f | 438f | -36f | 545f | 345f | 388f | -107f | 474f (r16) | `recordings/speed_benchmarks/prkd_v4/legs/r015_pit.npz` |  |
| 16 | W1 | `s01_bombs` | Blue Brinstar Elevator Room (`0x97B5→0x9E9F`) | 287f | 288f | +1f | 243f | 77f | 277f | +45f | 287f (r17) | `play_prkd_elevator_to_morph` |  |
| 17 | W1 | `s01_bombs` | Morph Ball Room (`0x9E9F→0x9F11`) | 1657f | 1478f | **-179f** | 1478f | 1319f | 1409f | 0f | 1657f (r18) | `play_prkd_morph_pickup` |  |
| 18 | W1 | `s01_bombs` | Construction Zone (`0x9F11→0xA107`) | 360f | 380f | +20f | 388f | 239f | 294f | -8f | 360f (r20) | `play_prkd_cz_to_first_missile` |  |
| 19 | W1 | `s01_bombs` | First Missile Room (`0xA107→0x9F11`) | 657f | 671f | +14f | 645f | 485f | 624f | +26f | 657f (r21) | `play_prkd_first_missile` |  |
| 20 | W1 | `s01_bombs` | Construction Zone (`0x9F11→0x9E9F`) | 746f | 375f | **-371f** | 343f | 166f | 289f | +32f | 746f (r22..24) | `play_prkd_cz_return` |  |
| 21 | W1 | `s01_bombs` | Morph Ball Room (`0x9E9F→0x97B5`) | 800f | 772f | -28f | 755f | 611f | 762f | +17f | 800f (r25) | `play_prkd_morph_return` |  |
| 22 | W1 | `s01_bombs` | Blue Brinstar Elevator Room (`0x97B5→0x975C`) | 372f | 367f | -5f | 366f | 151f | 294f | +1f | — | `play_prkd_elevator_to_pit` | bundled in V11 r26..28 (1,686f vs 3,281f = -1,595f) |
| 23 | W1 | `s01_bombs` | Pit Room (`0x975C→0x96BA`) | 542f | 553f | +11f | 499f | 316f | 435f | +54f | — | `crateria.pit_return_tas` | bundled in V11 r26..28 (1,686f vs 3,281f = -1,595f) |
| 24 | W1 | `s01_bombs` | Climb (`0x96BA→0x92FD`) | 772f | 769f | -3f | 980f | 811f | 766f | -211f | 1686f (r26..28) | `crateria.climb_return_tas` | V11 TAS climb return r26..28 (1,686f for R22-R24 vs 3,281f) |
| 25 | W1 | `s01_bombs` | Parlor and Alcatraz (`0x92FD→0x9879`) | 1041f | 705f | **-336f** | 792f | 634f | 708f | -87f | 1041f (r29) | `crateria.parlor_climb_to_flyway_tas` | V11 parlor_climb_to_flyway |
| 26 | W1 | `s01_bombs` | Flyway (`0x9879→0x9804`) | 505f | 437f | -68f | 413f | 198f | 338f | +24f | 505f (r30) | `crateria.flyway_to_bomb_torizo_fast` |  |
| 27 | W1 | `s01_bombs` | Bomb Torizo Room (`0x9804→0x9879`) | 2946f | 2279f | **-667f** | 2129f | 1916f | 723f | +150f | 2946f (r31+32) | `crateria.bomb_torizo_room` |  |
| 28 | W2 | `s02_alpha_pb` | Flyway (`0x9879→0x92FD`) | 362f | 350f | -12f | 358f | 175f | 375f | -8f | 362f (r33) | `crateria.flyway_to_parlor_fast` |  |
| 29 | W2 | `s02_alpha_pb` | Parlor and Alcatraz (`0x92FD→0x990D`) | 692f | 632f | -60f | 643f | 474f | 583f | -11f | 692f (r34) | `crateria.parlor_alcatraz_tas` | V11 parlor_alcatraz_beam |
| 30 | W2 | `s02_alpha_pb` | Terminator Room (`0x990D→0x99BD`) | 1060f | 888f | **-172f** | 915f | 728f | 838f | -27f | 1060f (r35) | `play_prkd_terminator_tas` |  |
| 31 | W2 | `s02_alpha_pb` | Green Pirates Shaft (`0x99BD→0x9969`) | 670f | 542f | **-128f** | 591f | 430f | 520f | -49f | — | `play_prkd_green_pirates_tas` | bundled in V11 r36..38 (1,538f vs 1,538f) |
| 32 | W2 | `s02_alpha_pb` | Lower Mushrooms (`0x9969→0x9938`) | 457f | 385f | -72f | 450f | 250f | 389f | -65f | — | `play_prkd_lower_mushrooms_tas` | bundled in V11 r36..38 |
| 33 | W2 | `s02_alpha_pb` | Green Brinstar Elevator Room (`0x9938→0x9AD9`) | 411f | 363f | -48f | 331f | 76f | 277f | +32f | 1538f (r36..38) | `play_prkd_green_elevator_tas` | V11 r36..38 (1,538f for R31-R33) |
| 34 | W2 | `s02_alpha_pb` | Green Brinstar Main Shaft (`0x9AD9→0x9BC8`) | 1029f | 897f | **-132f** | 873f | 673f | 978f | +24f | — | `play_main_shaft_to_early_supers` | V11 r39 bundles Early Supers + Bridge Missile |
| 35 | W2 | `s02_alpha_pb` | Early Supers Room (`0x9BC8→0x9AD9`) | 1574f | 1574f | 0f | 1110f | 909f | 879f | **+464f** | — | `play_supers_only_to_main_shaft` | V11 takes Bridge Missile |
| 36 | W2 | `s02_alpha_pb` | Green Brinstar Main Shaft (`0x9AD9→0x9CB3`) | 501f | 501f | 0f | 408f | 178f | 1591f | +93f | — | `play_main_shaft_to_dachora_with_super` | V11 r39 bundles Main Shaft -> Dachora |
| 37 | W2 | `s02_alpha_pb` | Dachora Room (`0x9CB3→0x9D19`) | 955f | 955f | 0f | 937f | 739f | 670f | +18f | 955f (r40) | `brinstar.dachora_to_big_pink_fast` |  |
| 38 | W2 | `s02_alpha_pb` | Big Pink (`0x9D19→0x9E52`) | 2198f | 2177f | -21f | 1963f | 1771f | 1375f | +214f | 1770f (r41..47) | `play_dachora_entry_missile_charge_fast` | V11 charge_fast (1,770f; skips Big Pink Missile, PRKD needs +Missile) |
| 39 | W2 | `s02_alpha_pb` | Green Hill Zone (`0x9E52→0x9FBA`) | 1012f | 1012f | 0f | 781f | 615f | 674f | +231f | — | `play_ghz_to_noob_clean` |  |
| 40 | W2 | `s02_alpha_pb` | Noob Bridge (`0x9FBA→0xA253`) | 805f | 805f | 0f | 600f | 378f | 502f | +205f | — | `play_noob_drops_search` |  |
| 41 | W2 | `s02_alpha_pb` | Red Tower (`0xA253→0xA2F7`) | 616f | 617f | +1f | 607f | 430f | — | +10f | — | `play_prkd_red_ascent` | PRKD climbs Red Tower with no HJ/Speed (V11 r127 has HJ/Speed) |
| 42 | W2 | `s02_alpha_pb` | Hellway (`0xA2F7→0xA322`) | 399f | 420f | +21f | 403f | 228f | — | +17f | 396f (r128) | `play_hellway_east` | V11 r128 uses Speed Booster (PRKD has no Speed yet) |
| 43 | W2 | `s02_alpha_pb` | Caterpillar Room (`0xA322→0xA3AE`) | 477f | 445f | -32f | 346f | 177f | — | +99f | 496f (r129) | `play_caterpillar_descent` | V11 moonfall |
| 44 | W2 | `s02_alpha_pb` | Alpha Power Bomb Room (`0xA3AE→0xA322`) | 981f | 980f | -1f | 825f | 641f | — | +155f | 964f (r130+131) | `play_alpha_pb_collect_and_return` | V11 alpha_pb collect+return |
| 45 | W2 | `s03_gravity` | Caterpillar Room (`0xA322→0x962A`) | 1227f | 1223f | -4f | 1120f | 968f | — | +103f | 1045f (r132) | `play_caterpillar_to_elevator_searched` | V11 r132 has no Cacatac Super farm |
| 46 | W2 | `s03_gravity` | Red Brinstar Elevator Room (`0x962A→0x948C`) | 416f | 390f | -26f | 441f | 283f | — | -51f | 391f (r133) | `play_elevator_to_kihunter_bombed` |  |
| 47 | W2 | `s03_gravity` | Crateria Kihunter Room (`0x948C→0x95FF`) | 624f | 638f | +14f | 600f | 444f | — | +38f | — | `play_prkd_kihunter_to_moat` | V11 r134..136 shinesparks across Moat/Ocean (PRKD has no Speed yet) |
| 48 | W2 | `s03_gravity` | The Moat (`0x95FF→0x93FE`) | 848f | 847f | -1f | 835f | 572f | — | +12f | — | `play_prkd_moat_to_west_ocean` | PRKD CWJ Moat Missile (no Speed) |
| 49 | W2 | `s03_gravity` | West Ocean (`0x93FE→0xCA08`) | 833f | 833f | 0f | 796f | 583f | — | +37f | — | `play_west_ocean_floor_run` | PRKD West Ocean floor run (no Speed) |
| 50 | W2 | `s03_gravity` | Wrecked Ship Entrance (`0xCA08→0xCAF6`) | 407f | 407f | 0f | 362f | 179f | — | +45f | 397f (r137) | `play_ws_entrance_to_main` |  |
| 51 | W2 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCC6F`) | 1209f | 1209f | 0f | 805f | 646f | 534f | **+404f** | 1205f (r138) | `play_ws_main_to_basement` |  |
| 52 | W2 | `s03_gravity` | Basement (`0xCC6F→0xCD13`) | 1023f | 1024f | +1f | 554f | 347f | 462f | **+470f** | 1024f (r139) | `play_ws_basement_stocked_arrival` |  |
| 53 | W2 | `s03_gravity` | Phantoon's Room (`0xCD13→0xCC6F`) | 6470f | 5758f | **-712f** | 3852f | 3641f | 2219f | **+1906f** | 5311f (r140) | `wrecked_ship.phantoon_search` |  |
| 54 | W3 | `s03_gravity` | Basement (`0xCC6F→0xCAF6`) | 594f | 597f | +3f | 497f | 309f | 491f | +100f | 601f (r141) | `play_basement_to_main` |  |
| 55 | W3 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCDA8`) | 558f | 558f | 0f | 425f | 260f | — | +133f | — | `play_prkd_main_to_west_super` |  |
| 56 | W3 | `s03_gravity` | Wrecked Ship West Super Room (`0xCDA8→0xCAF6`) | 791f | 790f | -1f | 710f | 519f | — | +80f | — | `play_prkd_west_super` |  |
| 57 | W3 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCA52`) | 1258f | 1258f | 0f | 918f | 762f | — | **+340f** | 1462f (r142) | `play_prkd_west_super_to_attic` |  |
| 58 | W3 | `s03_gravity` | Attic (`0xCA52→0x93FE`) | 921f | 1281f | +360f | 929f | 628f | — | **+352f** | 1862f (r143) | `play_prkd_attic_to_ocean` |  |
| 59 | W3 | `s03_gravity` | West Ocean (`0x93FE→0x9461`) | 1215f | 1215f | 0f | 944f | 767f | — | +271f | 992f (r144) | `play_ocean_to_pancakes` |  |
| 60 | W3 | `s03_gravity` | Pancakes and Wavers Room (`0x9461→0x968F`) | 374f | 384f | +10f | 301f | 141f | — | +83f | 366f (r145) | `play_pancakes_to_geemer` |  |
| 61 | W3 | `s03_gravity` | Homing Geemer Room (`0x968F→0xC98E`) | 283f | 294f | +11f | 276f | 42f | — | +18f | 283f (r146) | `play_geemer_to_bowling` |  |
| 62 | W3 | `s03_gravity` | Bowling Alley (`0xC98E→0xCE40`) | 2546f | 2561f | +15f | 2486f | 2335f | — | +75f | 2597f (r147) | `play_prkd_bowling_to_gravity` |  |
| 63 | W3 | `s03_gravity` | Gravity Suit Room (`0xCE40→0x93FE`) | 952f | 954f | +2f | 909f | 638f | — | +45f | 949f (r148+149) | `play_prkd_gravity_to_ocean` |  |
| 64 | W3 | `s04_wave` | West Ocean (`0x93FE→0x95FF`) | 636f | 615f | -21f | 574f | 414f | 534f | +41f | 580f (r150) | `play_west_ocean_to_moat` |  |
| 65 | W3 | `s04_wave` | The Moat (`0x95FF→0x948C`) | 456f | 382f | -74f | 337f | 163f | 246f | +45f | 425f (r151) | `play_moat_to_kihunter` |  |
| 66 | W3 | `s04_wave` | Crateria Kihunter Room (`0x948C→0x962A`) | 811f | 753f | -58f | 509f | 318f | — | +244f | 632f (r152) | `play_prkd_kihunter_to_elevator` |  |
| 67 | W3 | `s04_wave` | Red Brinstar Elevator Room (`0x962A→0xA322`) | 383f | 392f | +9f | 323f | 92f | — | +69f | 381f (r153) | `play_elevator_to_caterpillar` |  |
| 68 | W3 | `s04_wave` | Caterpillar Room (`0xA322→0xA2F7`) | 938f | 936f | -2f | 823f | 667f | — | +113f | 925f (r154) | `play_caterpillar_to_hellway` |  |
| 69 | W3 | `s04_wave` | Hellway (`0xA2F7→0xA253`) | 425f | 412f | -13f | 352f | 177f | — | +60f | 558f (r155) | `play_hellway_west` |  |
| 70 | W3 | `s04_wave` | Red Tower (`0xA253→0xA3DD`) | 1199f | 1164f | -35f | 763f | 605f | 504f | **+401f** | 1714f (r156..160) | `play_prkd_red_tower_to_skree` |  |
| 71 | W3 | `s04_wave` | Skree Boost Room (`0xA3DD→0xA408`) | 360f | 360f | 0f | 319f | 152f | 289f | +41f | 496f (r161) | `play_prkd_skree_to_below_spazer` |  |
| 72 | W3 | `s04_wave` | Below Spazer (`0xA408→0xA447`) | 818f | 818f | 0f | 501f | 350f | — | **+317f** | — | `play_prkd_below_spazer_to_spazer` |  |
| 73 | W3 | `s04_wave` | Spazer Room (`0xA447→0xA408`) | 1166f | 705f | **-461f** | 683f | 520f | — | +22f | — | `play_prkd_spazer_collect_return` |  |
| 74 | W3 | `s04_wave` | Below Spazer (`0xA408→0xCF54`) | 1411f | 614f | **-797f** | 582f | 423f | 322f | +32f | 407f (r162) | `play_spazer_top_to_west_fast` | V11 enters from lower west floor (skipped Spazer); PRKD drops from Spazer |
| 75 | W3 | `s04_wave` | West Maridia Tube Tunnel (`0xCF54→0xCEFB`) | 213f | 274f | +61f | 215f | 47f | 199f | +59f | 213f (r163) | `play_west_to_glass` |  |
| 76 | W3 | `s04_wave` | Maridia Tube (`0xCEFB→0xCF80`) | 516f | 491f | -25f | 412f | 241f | 202f | +79f | — | `play_prkd_tube_break_east` |  |
| 77 | W3 | `s04_wave` | Boyon Gate Hall (`0xCF80→0xA6A1`) | 263f | 263f | 0f | 247f | 41f | 210f | +16f | 881f (r235) | `play_east_to_warehouse` |  |
| 78 | W3 | `s04_wave` | Warehouse Entrance (`0xA6A1→0xA7DE`) | 382f | 382f | 0f | 280f | 77f | 425f | +102f | 383f (r236) | `play_warehouse_down_to_business` |  |
| 79 | W3 | `s04_wave` | Business Center (`0xA7DE→0xAA41`) | 1013f | 1011f | -2f | 891f | 695f | 207f | +120f | — | `play_business_to_hj_shaft_fast` | V11 r84 bundles Business->HJ->Cathedral (4,446f) |
| 80 | W3 | `s04_wave` | Hi Jump Energy Tank Room (`0xAA41→0xA9E5`) | 657f | 695f | +38f | 886f | 706f | 1154f | -191f | — | `play_hj_shaft_to_hj_room_fast` | bundled in V11 r84 |
| 81 | W3 | `s04_wave` | Hi Jump Boots Room (`0xA9E5→0xAA41`) | 850f | 897f | +47f | 753f | 577f | 739f | +144f | — | `play_prkd_hj_room_to_shaft` | bundled in V11 r84 |
| 82 | W3 | `s04_wave` | Hi Jump Energy Tank Room (`0xAA41→0xA7DE`) | 1523f | 1490f | -33f | 488f | 321f | 418f | **+1002f** | — | `play_hj_shaft_to_business_fast` | bundled in V11 r84 |
| 83 | W3 | `s04_wave` | Business Center (`0xA7DE→0xA815`) | 403f | 606f | +203f | 406f | 202f | 304f | +200f | 458f (r111) | `play_prkd_business_to_ice_gate` |  |
| 84 | W3 | `s04_wave` | Ice Beam Gate Room (`0xA815→0xA75D`) | 442f | 440f | -2f | 375f | 216f | 301f | +65f | 395f (r112) | `play_prkd_ice_gate_to_acid` |  |
| 85 | W3 | `s04_wave` | Ice Beam Trippers Room (`0xA75D→0xA8B9`) | 719f | 391f | **-328f** | 344f | 174f | 220f | +47f | 652f (r113) | `play_ice_acid_to_snake_fast` |  |
| 86 | W3 | `s04_wave` | Ice Beam Snake Room (`0xA8B9→0xA890`) | 897f | 821f | -76f | 360f | 198f | 344f | **+461f** | 848f (r114..115) | `play_ice_snake_to_ice_fast` | V11 r114..115 (848f for Snake+Ice pickup) |
| 87 | W3 | `s04_wave` | Ice Beam Room (`0xA890→0xA8B9`) | 219f | 219f | 0f | 666f | 497f | 641f | -447f | — | `play_ice_to_snake_fast` | bundled in V11 r116..119 (1,419f for R87-R90 vs PRKD 1,459f) |
| 88 | W3 | `s04_wave` | Ice Beam Snake Room (`0xA8B9→0xA75D`) | 411f | 411f | 0f | 387f | 229f | 349f | +24f | — | `play_ice_snake_to_acid_fast` | bundled in V11 r116..119 |
| 89 | W3 | `s04_wave` | Ice Beam Trippers Room (`0xA75D→0xA815`) | 495f | 495f | 0f | 336f | 150f | 287f | +159f | — | `play_ice_acid_to_gate_mockball` | bundled in V11 r116..119 |
| 90 | W3 | `s04_wave` | Ice Beam Gate Room (`0xA815→0xA7DE`) | 334f | 334f | 0f | 372f | 208f | 336f | -38f | 1419f (r116..119) | `play_ice_gate_run_to_business` | V11 r116..119 (1,419f for R87-R90 vs PRKD 1,459f) |
| 91 | W3 | `s04_wave` | Business Center (`0xA7DE→0xA7B3`) | 316f | 316f | 0f | 240f | 61f | 795f | +76f | 4446f (r84) | `play_business_ice_lip_to_cathedral` |  |
| 92 | W3 | `s04_wave` | Cathedral Entrance (`0xA7B3→0xA788`) | 567f | 567f | 0f | 459f | 291f | 439f | +108f | 570f (r85) | `norfair.cathedral_entrance_fast` |  |
| 93 | W3 | `s04_wave` | Cathedral (`0xA788→0xAFA3`) | 618f | 613f | -5f | 528f | 325f | 451f | +85f | 674f (r86) | `norfair.cathedral_fast` |  |
| 94 | W3 | `s04_wave` | Rising Tide (`0xAFA3→0xACB3`) | 1833f | 770f | **-1063f** | 616f | 443f | 521f | +154f | 963f (r87) | `play_rising_tide_to_bubble` |  |
| 95 | W3 | `s04_wave` | Bubble Mountain (`0xACB3→0xB07A`) | 769f | 906f | +137f | 721f | 561f | 444f | +185f | 609f (r88..93) | `play_prkd_bubble_to_bat_cave` |  |
| 96 | W3 | `s04_wave` | Bat Cave (`0xB07A→0xACF0`) | 573f | 748f | +175f | 375f | 188f | 323f | **+373f** | 423f (r94..95) | `norfair.bat_cave_to_speed_fast` |  |
| 97 | W3 | `s04_wave` | Speed Booster Hall (`0xACF0→0xAD1B`) | 1011f | 979f | -32f | 759f | 575f | 725f | +220f | 1716f (r96) | `norfair.speed_hall_to_speed_room` | V11 r96 (1,716f for Hall+Speed pickup vs PRKD R97+R98 = 2,095f) |
| 98 | W3 | `s04_wave` | Speed Booster Room (`0xAD1B→0xACF0`) | 1074f | 755f | **-319f** | 726f | 514f | 681f | +29f | — | `play_prkd_speed_pickup_to_hall_fast` | bundled in V11 r96 (collect) + r97..98 (exit) |
| 99 | W3 | `s04_wave` | Speed Booster Hall (`0xACF0→0xB07A`) | 620f | 628f | +8f | 539f | 338f | 520f | +89f | 964f (r97..98) | `play_speed_hall_to_bat_cave` | V11 r97..98 (964f for Speed exit+Hall return) |
| 100 | W3 | `s04_wave` | Bat Cave (`0xB07A→0xACB3`) | 1361f | 1361f | 0f | 547f | 382f | 344f | **+814f** | 2524f (r99) | `play_prkd_bat_cave_return_ridley_stock` |  |
| 101 | W3 | `s04_wave` | Bubble Mountain (`0xACB3→0xAD5E`) | 354f | 354f | 0f | 312f | 114f | 256f | +42f | 313f (r100) | `norfair.bubble_to_single_searched` |  |
| 102 | W3 | `s04_wave` | Single Chamber (`0xAD5E→0xADAD`) | 470f | 470f | 0f | 392f | 176f | 347f | +78f | 464f (r101) | `norfair.single_to_double_searched` |  |
| 103 | W3 | `s04_wave` | Double Chamber (`0xADAD→0xADDE`) | 730f | 934f | +204f | 931f | 761f | 897f | +3f | 1576f (r102..103) | `play_double_chamber_to_wave_skip_pack` | V11 r102..103 includes Wave pickup (1,576f vs PRKD R103+R104 = 1,488f) |
| 104 | W3 | `s04_wave` | Wave Beam Room (`0xADDE→0xADAD`) | 727f | 731f | +4f | 700f | 509f | 657f | +31f | 259f (r104) | `play_wave_pickup_to_double_chamber` | V11 r104 exit only (259f; pickup in r102..103) |
| 105 | W3 | `s05_ridley` | Double Chamber (`0xADAD→0xAD5E`) | 627f | 627f | 0f | 483f | 272f | 441f | +144f | 559f (r105) | `norfair.double_to_single_searched` |  |
| 106 | W3 | `s05_ridley` | Single Chamber (`0xAD5E→0xAE07`) | 394f | 394f | 0f | 374f | 174f | — | +20f | — | `play_single_chamber_to_spiky` |  |
| 107 | W3 | `s05_ridley` | Spiky Platforms Tunnel (`0xAE07→0xAE32`) | 547f | 547f | 0f | 654f | 484f | — | -107f | — | `play_spiky_platforms_to_volcano` |  |
| 108 | W3 | `s05_ridley` | Volcano Room (`0xAE32→0xAE74`) | 700f | 700f | 0f | 624f | 449f | — | +76f | — | `play_volcano_to_kronic` |  |
| 109 | W3 | `s05_ridley` | Kronic Boost Room (`0xAE74→0xAF14`) | 1114f | 623f | **-491f** | 510f | 347f | — | +113f | 881f (r246) | `play_prkd_kronic_boost_high_bomb` |  |
| 110 | W3 | `s05_ridley` | Lava Dive Room (`0xAF14→0xAF3F`) | 1236f | 1238f | +2f | 629f | 412f | — | **+609f** | 960f (r247) | `play_prkd_lava_dive` |  |
| 111 | W3 | `s05_ridley` | Lower Norfair Elevator (`0xAF3F→0xB236`) | 430f | 430f | 0f | 305f | 79f | — | +125f | 418f (r248) | `norfair.ln_elevator_down` |  |
| 112 | W3 | `s05_ridley` | Main Hall (`0xB236→0xB3A5`) | 1109f | 1110f | +1f | 896f | 710f | — | +214f | — | `play_prkd_main_hall_east` |  |
| 113 | W3 | `s05_ridley` | Fast Pillars Setup Room (`0xB3A5→0xB457`) | 623f | 725f | +102f | 532f | 375f | — | +193f | 229f (r259) | `play_prkd_fast_pillars_setup` |  |
| 114 | W3 | `s05_ridley` | Pillar Room (`0xB457→0xB4AD`) | 1197f | 410f | **-787f** | 406f | 214f | — | +4f | 885f (r260) | `play_prkd_pillar_room` |  |
| 115 | W3 | `s05_ridley` | The Worst Room In The Game (`0xB4AD→0xB4E5`) | 1075f | 1060f | -15f | 888f | 647f | — | +172f | 850f (r261) | `play_prkd_worst_room` |  |
| 116 | W3 | `s05_ridley` | Amphitheatre (`0xB4E5→0xB585`) | 1205f | 1225f | +20f | 921f | 727f | — | **+304f** | 1224f (r262) | `play_prkd_amphitheatre` |  |
| 117 | W3 | `s05_ridley` | Red Kihunter Shaft (`0xB585→0xB5D5`) | 1646f | 1638f | -8f | 1141f | 955f | 943f | **+497f** | 1620f (r263..265) | `play_prkd_red_kihunter` |  |
| 118 | W3 | `s05_ridley` | Wasteland (`0xB5D5→0xB62B`) | 1376f | 1376f | 0f | 1038f | 867f | 1356f | **+338f** | 1787f (r266) | `play_prkd_wasteland` |  |
| 119 | W3 | `s05_ridley` | Metal Pirates Room (`0xB62B→0xB482`) | 2069f | 913f | **-1156f** | 915f | 753f | 570f | -2f | 1013f (r267..268) | `play_metal_pirates_echo_room` |  |
| 120 | W3 | `s05_ridley` | Plowerhouse Room (`0xB482→0xB37A`) | 545f | 498f | -47f | 322f | 153f | 289f | +176f | 487f (r269) | `play_prkd_plowerhouse` |  |
| 121 | W3 | `s05_ridley` | Lower Norfair Farming Room (`0xB37A→0xB32E`) | 815f | 787f | -28f | 802f | 494f | 495f | -15f | 974f (r270) | `play_prkd_farming_to_ridley` |  |
| 122 | W3 | `s06_kraid_varia` | Ridley's Room (`0xB32E→0xB37A`) | 6550f | 5143f | **-1407f** | 3864f | 3647f | 2674f | **+1279f** | 407f (r274) | `play_ridley_steer` |  |
| 123 | W4 | `s06_kraid_varia` | Lower Norfair Farming Room (`0xB37A→0xB482`) | 1288f | 601f | **-687f** | 575f | 412f | 508f | +26f | 708f (r275) | `play_prkd_ln_farming_return` |  |
| 124 | W4 | `s06_kraid_varia` | Plowerhouse Room (`0xB482→0xB62B`) | 571f | 479f | -92f | 370f | 200f | 392f | +109f | 707f (r276) | `play_prkd_plowerhouse_return` |  |
| 125 | W4 | `s06_kraid_varia` | Metal Pirates Room (`0xB62B→0xB5D5`) | 512f | 361f | **-151f** | 335f | 138f | 299f | +26f | 477f (r277) | `play_prkd_metal_pirates_return` |  |
| 126 | W4 | `s06_kraid_varia` | Wasteland (`0xB5D5→0xB585`) | 1385f | 1535f | +150f | 980f | 813f | 727f | **+555f** | 1602f (r278) | `play_prkd_wasteland_return` |  |
| 127 | W4 | `s06_kraid_varia` | Red Kihunter Shaft (`0xB585→0xB6EE`) | 1749f | 1723f | -26f | 1084f | 906f | 678f | **+639f** | 1803f (r279) | `play_prkd_red_kihunter_return` |  |
| 128 | W4 | `s06_kraid_varia` | Lower Norfair Fireflea Room (`0xB6EE→0xB510`) | 679f | 725f | +46f | 554f | 390f | 359f | +171f | 1067f (r280) | `play_prkd_fireflea_return` |  |
| 129 | W4 | `s06_kraid_varia` | Lower Norfair Spring Ball Maze (`0xB510→0xB656`) | 450f | 450f | 0f | 379f | 183f | 469f | +71f | 678f (r281) | `play_prkd_spring_ball_maze_return` |  |
| 130 | W4 | `s06_kraid_varia` | Three Musketeers' Room (`0xB656→0xAD5E`) | 1360f | 1142f | **-218f** | 958f | 729f | 763f | +184f | 1283f (r282) | `play_prkd_three_musketeers_return` |  |
| 131 | W4 | `s06_kraid_varia` | Single Chamber (`0xAD5E→0xACB3`) | 1445f | 1425f | -20f | 869f | 679f | 857f | **+556f** | 1362f (r283) | `play_prkd_single_chamber_return` | V11 r283 LN escape return (has SJ) |
| 132 | W4 | `s06_kraid_varia` | Bubble Mountain (`0xACB3→0xAF72`) | 920f | 935f | +15f | 624f | 458f | 585f | **+311f** | 1052f (r107) | `play_prkd_bubble_direct_to_farm` |  |
| 133 | W4 | `s06_kraid_varia` | Upper Norfair Farming Room (`0xAF72→0xB106`) | 314f | 314f | 0f | 271f | 99f | 259f | +43f | 306f (r287) | `play_un_farm_to_frog_speedway` |  |
| 134 | W4 | `s06_kraid_varia` | Frog Speedway (`0xB106→0xB167`) | 419f | 419f | 0f | 372f | 216f | 367f | +47f | 419f (r288) | `play_frog_speedway_return` |  |
| 135 | W4 | `s06_kraid_varia` | Frog Savestation (`0xB167→0xA7DE`) | 281f | 281f | 0f | 214f | 43f | 209f | +67f | 281f (r289) | `play_frog_save_return` |  |
| 136 | W4 | `s06_kraid_varia` | Business Center (`0xA7DE→0xA6A1`) | 982f | 981f | -1f | 901f | 697f | 668f | +80f | 813f (r120) | `norfair.business_super_to_warehouse_search` | V11 r120 business_super_to_warehouse_search (no SJ!) |
| 137 | W4 | `s06_kraid_varia` | Warehouse Entrance (`0xA6A1→0xA471`) | 771f | 775f | +4f | 545f | 380f | 327f | +230f | 798f (r61..68) | `play_prkd_warehouse_to_zeela` |  |
| 138 | W4 | `s06_kraid_varia` | Warehouse Zeela Room (`0xA471→0xA4DA`) | 815f | 815f | 0f | 455f | 295f | 440f | **+360f** | 1109f (r69) | `play_prkd_zeela_to_kihunter` |  |
| 139 | W4 | `s06_kraid_varia` | Warehouse Kihunter Room (`0xA4DA→0xA521`) | 622f | 623f | +1f | 423f | 209f | 330f | +200f | 723f (r70) | `play_prkd_kihunter_to_baby_kraid` |  |
| 140 | W4 | `s06_kraid_varia` | Baby Kraid Room (`0xA521→0xA56B`) | 1748f | 440f | **-1308f** | 372f | 213f | 541f | +68f | 1709f (r71) | `play_prkd_baby_kraid_to_eye` |  |
| 141 | W4 | `s06_kraid_varia` | Kraid Eye Door Room (`0xA56B→0xA59F`) | 458f | 481f | +23f | 336f | 175f | 362f | +145f | 450f (r72) | `play_eye_to_kraid_searched` |  |
| 142 | W4 | `s06_kraid_varia` | Kraid Room (`0xA59F→0xA6E2`) | 1814f | 1854f | +40f | 1395f | 1237f | 1264f | **+459f** | 1796f (r73) | `play_prkd_kraid_to_varia` | V11 kraid.adaptive_kill (needs Supers for quick-kill) |
| 143 | W5 | `s06_kraid_varia` | Varia Suit Room (`0xA6E2→0xA59F`) | 824f | 824f | 0f | 822f | 656f | 804f | +2f | 829f (r74+75) | `play_prkd_varia_collect_and_return` | V11 varia_collect + varia_to_kraid |
| 144 | W5 | `s07_draygon` | Kraid Room (`0xA59F→0xA56B`) | 293f | 293f | 0f | 289f | 125f | 286f | +4f | 304f (r76) | `kraid.kraid_to_eye_searched` |  |
| 145 | W5 | `s07_draygon` | Kraid Eye Door Room (`0xA56B→0xA521`) | 363f | 334f | -29f | 315f | 146f | 289f | +19f | 340f (r77) | `kraid.eye_to_baby_tas` | V11 TAS follow: kraid.eye_to_baby_tas |
| 146 | W5 | `s07_draygon` | Baby Kraid Room (`0xA521→0xA4DA`) | 446f | 442f | -4f | 438f | 217f | 451f | +4f | 509f (r78) | `kraid.baby_kraid_return_tas` | V11 TAS follow: kraid.baby_kraid_return_tas |
| 147 | W5 | `s07_draygon` | Warehouse Kihunter Room (`0xA4DA→0xA471`) | 328f | 311f | -17f | 340f | 185f | 381f | -29f | 315f (r79) | `kraid.kihunter_return_tas` | V11 TAS follow: kraid.kihunter_return_tas |
| 148 | W5 | `s07_draygon` | Warehouse Zeela Room (`0xA471→0xA6A1`) | 500f | 625f | +125f | 434f | 281f | 383f | +191f | 606f (r82) | `play_prkd_zeela_return` |  |
| 149 | W5 | `s07_draygon` | Warehouse Entrance (`0xA6A1→0xCF80`) | 526f | 528f | +2f | 350f | 181f | 354f | +178f | 330f (r291) | `play_prkd_warehouse_east_to_boyon` | V11 red_tower.warehouse_return |
| 150 | W5 | `s07_draygon` | Boyon Gate Hall (`0xCF80→0xCEFB`) | 246f | 246f | 0f | 209f | 42f | — | +37f | 208f (r292) | `red_tower.boyon_return` |  |
| 151 | W5 | `s07_draygon` | Maridia Tube (`0xCEFB→0xCFC9`) | 580f | 562f | -18f | 334f | 91f | — | +228f | 864f (r164..199) | `play_prkd_broken_tube_to_main_street` | V11 tube_direct breaks glass too; PRKD glass already broken |
| 152 | W5 | `s07_draygon` | Main Street (`0xCFC9→0xD017`) | 448f | 408f | -40f | 361f | 163f | — | +47f | — | `play_prkd_main_street_to_fish_tank` |  |
| 153 | W5 | `s07_draygon` | Fish Tank (`0xD017→0xD0B9`) | 908f | 719f | **-189f** | 326f | 137f | — | **+393f** | — | `play_prkd_fish_tank_to_everest` |  |
| 154 | W5 | `s07_draygon` | Mt. Everest (`0xD0B9→0xD1A3`) | 869f | 996f | +127f | 455f | 288f | — | **+541f** | 1243f (r201) | `play_prkd_everest_from_fish_tank` |  |
| 155 | W5 | `s07_draygon` | Crab Shaft (`0xD1A3→0xD5A7`) | 499f | 553f | +54f | 367f | 182f | — | +186f | 699f (r202) | `play_prkd_crab_shaft` |  |
| 156 | W5 | `s07_draygon` | Aqueduct (`0xD5A7→0xD617`) | 912f | 938f | +26f | 576f | 427f | — | **+362f** | 905f (r203) | `play_prkd_aqueduct_walljump` |  |
| 157 | W5 | `s07_draygon` | Botwoon Hallway (`0xD617→0xD95E`) | 710f | 712f | +2f | 562f | 352f | — | +150f | 713f (r204) | `play_botwoon_hallway_direct` |  |
| 158 | W5 | `s07_draygon` | Botwoon's Room (`0xD95E→0xD7E4`) | 2037f | 2524f | +487f | 1080f | 856f | — | **+1444f** | 3090f (r205) | `play_botwoon_stocked` |  |
| 159 | W5 | `s07_draygon` | Botwoon Energy Tank Room (`0xD7E4→0xD913`) | 1248f | 1227f | -21f | 1155f | 953f | — | +72f | — | `play_botwoon_etank_to_halfie` | bundled in V11 r206..208 (2,184f vs PRKD R159-R161 = 2,136f) |
| 160 | W5 | `s07_draygon` | Halfie Climb Room (`0xD913→0xD72A`) | 361f | 361f | 0f | 343f | 164f | 318f | +18f | — | `play_halfie_charge_to_colosseum` | bundled in V11 r206..208 |
| 161 | W5 | `s07_draygon` | Colosseum (`0xD72A→0xD78F`) | 614f | 639f | +25f | 519f | 350f | 934f | +120f | 2184f (r206..208) | `play_colosseum_spark_to_precious` | V11 r206..208 (2,184f for R159-R161 vs PRKD 2,136f) |
| 162 | W5 | `s07_draygon` | The Precious Room (`0xD78F→0xDA60`) | 821f | 1023f | +202f | 455f | 225f | 397f | **+568f** | 848f (r209) | `play_precious_room_keep_super` |  |
| 163 | W5 | `s07_draygon` | Draygon's Room (`0xDA60→0xD78F`) | 3969f | 3984f | +15f | 2978f | 2760f | 2589f | **+1006f** | 3746f (r210) | `play_draygon_to_precious` | V11 draygon_clean exits to SJ room; PRKD exits back to Precious |
| 164 | W6 | `s08_g4` | The Precious Room (`0xD78F→0xD72A`) | 325f | 325f | 0f | 336f | 156f | 410f | -11f | 354f (r214) | `play_prkd_precious_return` |  |
| 165 | W6 | `s08_g4` | Colosseum (`0xD72A→0xD913`) | 1593f | 1305f | **-288f** | 507f | 331f | 856f | **+798f** | 2309f (r215) | `play_prkd_colosseum_return` |  |
| 166 | W6 | `s08_g4` | Halfie Climb Room (`0xD913→0xD7E4`) | 338f | 331f | -7f | 340f | 163f | — | -9f | — | `play_prkd_halfie_to_botwoon_etank` |  |
| 167 | W6 | `s08_g4` | Botwoon Energy Tank Room (`0xD7E4→0xD95E`) | 548f | 535f | -13f | 365f | 200f | — | +170f | — | `play_prkd_botwoon_etank_return` |  |
| 168 | W6 | `s08_g4` | Botwoon's Room (`0xD95E→0xD617`) | 354f | 354f | 0f | 253f | 79f | — | +101f | — | `play_prkd_botwoon_room_return` |  |
| 169 | W6 | `s08_g4` | Botwoon Hallway (`0xD617→0xD5A7`) | 479f | 481f | +2f | 444f | 270f | — | +37f | — | `play_prkd_botwoon_hallway_return` |  |
| 170 | W6 | `s08_g4` | Aqueduct (`0xD5A7→0xD1A3`) | 596f | 597f | +1f | 396f | 224f | — | +201f | — | `play_prkd_aqueduct_return` |  |
| 171 | W6 | `s08_g4` | Crab Shaft (`0xD1A3→0xD0B9`) | 446f | 444f | -2f | 380f | 173f | — | +64f | — | `play_prkd_crab_shaft_return` |  |
| 172 | W6 | `s08_g4` | Mt. Everest (`0xD0B9→0xD104`) | 1645f | 1081f | **-564f** | 472f | 305f | — | **+609f** | — | `play_prkd_everest_to_red_fish` |  |
| 173 | W6 | `s08_g4` | Red Fish Room (`0xD104→0xA322`) | 681f | 762f | +81f | 655f | 421f | — | +107f | — | `play_prkd_red_fish_to_caterpillar` |  |
| 174 | W6 | `s08_g4` | Caterpillar Room (`0xA322→0x962A`) | 924f | 924f | 0f | 842f | 699f | — | +82f | 1093f (r303) | `play_prkd_caterpillar_from_red_fish` | V11 r303 has SJ (PRKD enters from Red Fish) |
| 175 | W6 | `s08_g4` | Red Brinstar Elevator Room (`0x962A→0x948C`) | 351f | 342f | -9f | 315f | 150f | — | +27f | 399f (r304) | `play_elevator_to_kihunter_bombed` |  |
| 176 | W6 | `s08_g4` | Crateria Kihunter Room (`0x948C→0x95D4`) | 506f | 500f | -6f | 387f | 235f | 298f | +113f | 700f (r305) | `play_prkd_crateria_kihunter_return` |  |
| 177 | W6 | `s08_g4` | Crateria Tube (`0x95D4→0x91F8`) | 299f | 295f | -4f | 269f | 25f | 177f | +26f | 296f (r306) | `tourian.crateria_tube_return` |  |
| 178 | W6 | `s08_g4` | Landing Site (`0x91F8→0x92FD`) | 1599f | 1601f | +2f | 461f | 233f | 407f | **+1140f** | 1600f (r307) | `play_prkd_landing_site_gunship_refill` | V11 Gunship refill |
| 179 | W6 | `s08_g4` | Parlor and Alcatraz (`0x92FD→0x990D`) | 681f | 680f | -1f | 472f | 310f | 399f | +208f | 716f (r308) | `play_prkd_parlor_to_terminator` |  |
| 180 | W6 | `s08_g4` | Terminator Room (`0x990D→0x99BD`) | 415f | 415f | 0f | 370f | 191f | 331f | +45f | 425f (r309) | `tourian.terminator_to_green_pirates` |  |
| 181 | W6 | `s08_g4` | Green Pirates Shaft (`0x99BD→0xA5ED`) | 647f | 647f | 0f | 706f | 552f | 501f | -59f | 647f (r310) | `tourian.green_pirates_fast` |  |
| 182 | W6 | `s08_g4` | Statues Hallway (`0xA5ED→0xA66A`) | 392f | 392f | 0f | 406f | 189f | 339f | -14f | 392f (r311) | `tourian.statues_hallway_sprint` |  |
| 183 | W6 | `s08_g4` | Statues Room (`0xA66A→0xDAAE`) | 3234f | 3233f | -1f | 3278f | 3070f | 3121f | -45f | 3234f (r312) | `tourian.statues_room_to_tourian` |  |
| 184 | W6 | `s09_big_boy` | Tourian First Room (`0xDAAE→0xDAE1`) | 887f | 887f | 0f | 755f | 598f | 789f | +132f | 887f (r313..315) | `tourian.first_room_direct` |  |
| 185 | W6 | `s09_big_boy` | Metroid Room 1 (`0xDAE1→0xDB31`) | 529f | 581f | +52f | 630f | 470f | 493f | -49f | — | `play_metroid_room_1_searched` | bundled in V11 r316..319 (2,128f vs PRKD R185-R188 = 2,064f) |
| 186 | W6 | `s09_big_boy` | Metroid Room 2 (`0xDB31→0xDB7D`) | 484f | 485f | +1f | 379f | 208f | 290f | +106f | — | `play_metroid_room_2_searched` | bundled in V11 r316..319 |
| 187 | W6 | `s09_big_boy` | Metroid Room 3 (`0xDB7D→0xDBCD`) | 684f | 594f | -90f | 561f | 400f | 524f | +33f | — | `play_metroid_room_3_searched` | bundled in V11 r316..319 |
| 188 | W6 | `s09_big_boy` | Metroid Room 4 (`0xDBCD→0xDC19`) | 507f | 513f | +6f | 582f | 372f | 402f | -69f | 2128f (r316..319) | `play_metroid_room_4_searched` | V11 r316..319 (2,128f for R185-R188 vs PRKD 2,064f) |
| 189 | W6 | `s09_big_boy` | Tourian Hopper Room (`0xDC19→0xDC65`) | 292f | 415f | +123f | 273f | 108f | 291f | +142f | 303f (r320) | `play_hopper_room_searched` |  |
| 190 | W6 | `s09_big_boy` | Dust Torizo Room (`0xDC65→0xDCB1`) | 278f | 277f | -1f | 274f | 101f | 252f | +3f | 271f (r321) | `play_dust_torizo_searched` |  |
| 191 | W6 | `s09_big_boy` | Big Boy Room (`0xDCB1→0xDCFF`) | 2581f | 2578f | -3f | 1527f | 1319f | 1392f | **+1051f** | 3191f (r322..323) | `play_big_boy_fast_drain` |  |
| 192 | W6 | `s10_ship` | Seaweed Room (`0xDCFF→0xDDC4`) | 1150f | 1158f | +8f | 307f | 115f | 324f | **+851f** | 259f (r326) | `play_seaweed_to_eye_after_skip` | V11 r326 is direct (259f); with Recharge r324+325+326 = 1,132f |
| 193 | W6 | `s10_ship` | Tourian Eye Door Room (`0xDDC4→0xDDF3`) | 618f | 618f | 0f | 581f | 422f | 534f | +37f | 573f (r327) | `play_eye_door_searched` |  |
| 194 | W6 | `s10_ship` | Rinka Shaft (`0xDDF3→0xDD58`) | 445f | 445f | 0f | 294f | 116f | 266f | +151f | 406f (r328..330) | `tourian.rinka_shaft_direct` |  |
| 195 | W6 | `s10_ship` | Mother Brain Room (`0xDD58→0xDE4D`) | 15918f | 16098f | +180f | 14667f | 14503f | 10190f | **+1431f** | 13799f (r331+332) | `play_mother_brain_full_wide` | V11 r331+332 has Plasma Beam (PRKD has Spazer) |
| 196 | W7 | `s10_ship` | Tourian Escape Room 1 (`0xDE4D→0xDE7A`) | 286f | 280f | -6f | 305f | 130f | 266f | -25f | 293f (r333) | `escape.room1_tas` |  |
| 197 | W7 | `s10_ship` | Tourian Escape Room 2 (`0xDE7A→0xDEA7`) | 347f | 257f | -90f | 270f | 96f | 244f | -13f | 257f (r334) | `escape.room2_tas` |  |
| 198 | W7 | `s10_ship` | Tourian Escape Room 3 (`0xDEA7→0xDEDE`) | 627f | 625f | -2f | 542f | 368f | 435f | +83f | 440f (r335) | `escape.room3_spark` |  |
| 199 | W7 | `s10_ship` | Tourian Escape Room 4 (`0xDEDE→0x96BA`) | 1889f | 1585f | **-304f** | 1149f | 960f | 1012f | **+436f** | 1204f (r336) | `escape.room4_nosj` |  |
| 200 | W7 | `s10_ship` | Climb (`0x96BA→0x92FD`) | 588f | 579f | -9f | 483f | 318f | 481f | +96f | 498f (r337) | `escape.climb_spark` | V11 escape.climb_spark |
| 201 | W7 | `s10_ship` | Parlor and Alcatraz (`0x92FD→0x91F8`) | 729f | 745f | +16f | 703f | 546f | 573f | +42f | 728f (r338) | `escape.parlor_beam` |  |
| 202 | W7 | `s10_ship` | Landing Site (`0x91F8→Ship`) | 947f | 944f | -3f | 890f | 892f | 286f | +54f | 875f (r339) | `play_ship_launch_searched` |  |
