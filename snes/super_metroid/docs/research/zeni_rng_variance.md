# ShinyZeni Multi-VOD RNG Variance, WR Luck & Economy Cascade Analysis

> **Auto-generated** from `zeni_ammo_ledger.csv` (**28 ShinyZeni sub-41 VODs**, rows `R002–R202`), `PRKD_WR_ROOMS.csv`, `prkd_v13_pass4_rows` (`149,631f` matched / `+4550f` vs WR), and prkd_v13_pass5_rows (complete) (`148,150f` matched / `+3069f` vs WR).
> Re-run cleanly on any expanded VOD corpus via:
> ```bash
> uv run python /home/v/.gemini/antigravity-cli/brain/1f6a7617-e967-40db-a237-81f08be30bff/scratch/analyze_zeni_variance.py
> ```

## Executive Summary

1. **Stop overfitting to the single `40:22 WR` (`NmMx9s-77Qo`) tape — it is a tale of 3 lucky bosses hiding ~15+ seconds of bad drops & slow rooms.**
   - Across all **194 WR-observed ledger rooms**, WR room RTA is **`1519.19s`** vs Zeni median **`1515.39s`** (`+3.80s`), and including WR's `R195` Mother Brain (`~243.37s` from `PRKD_WR_ROOMS.csv` vs median `246.09s`, `-2.72s`), WR's normalized 201-room RTA is **`1793.48s`** vs Zeni's Sum-of-Medians **`1792.41s`** (`+1.07s`) and **Zeni's Sum-of-Best (Golds) `1724.35s`** — meaning **there are `69.13s` (`~4,148f`) of proven human time FASTER than 40:22 WR** inside Zeni's own other VODs!
   - **Just 3 boss rooms explain `-14.18s` of WR's luck vs median**: `R053` Phantoon (`40.97s` vs `49.85s`, **`-8.88s`**), `R122` Ridley (`63.83s` vs `66.41s`, **`-2.58s`**), and `R195` Mother Brain (`~243.37s` vs `246.09s`, **`-2.72s`**). Outside those 3 bosses, WR is actually **SLOWER** than Zeni's Sum-of-Medians (`+15.26s` net across the other 192 observed rooms)!
   - **WR finished DEAD LAST (Rank `28/28` or `N/N`) in 3 rooms** losing ≥0.25s vs median (notably `R159` Botwoon E-Tank `+1.73s`, `R045` Caterpillar `+1.50s`, `R100` Bat Cave `+1.42s`, `R029` Parlor `+0.88s`, `R142` Kraid `+0.68s`, `R055` WS Main `+0.62s`, `R129` Spring Ball Maze `+0.59s`), plus `R185` Metroid 1 (`+2.09s`, 13/14) and `R130` Three Musketeers (`+2.08s`, 12/14).
2. **Hidden non-WR Zeni strats beat 40:22 WR by 1.1–3.1s per room:**
   - **`R122` Ridley (`dbDYK6db_uo` 60.78s, `oae_m30-cfI` 61.28s, `-3.05s` vs WR)**: Entering with **`S=10, PB=5`** (vs WR's `PB=4`) unlocks 5-PB + 10-Super melts (`63.2s` avg for `S=10` vs `70.9s` for `S<10`, **`-7.71s`**!).
   - **`R163` Draygon (`BrtygvDbT_A` 42.88s, `-2.68s` vs WR)**: Early `-57` belly/grab + **2-PB, 9-Missile kill** skips the entire 33.5–35.9s 6-Missile volley.
   - **`R095` Bubble Mountain (`-ip4LDwDpeo` 4.39s, `k_YR4THHWxE` 4.53s, `-2.60s` vs WR)**: Entering with **`S>=6`** skips enemy farming completely.
   - **`R100` Bat Cave (`0sm2rKllXGg` 4.64s, `-1.93s` vs WR)** & **`R068` Caterpillar (`dbDYK6db_uo` 11.12s, `-1.53s` vs WR)**: Both directly unlocked by exiting `R053` Phantoon with `S>=4` instead of WR's cursed `S=1` (`got_S=0`).
   - **`R185` Metroid 1 (`GigbkkRLxFM` 7.67s, `-3.10s` vs WR)** & **`R187` Metroid 3 (`GigbkkRLxFM` 6.56s, `-1.51s` vs WR)**: Carrying `S=10` enables 1–2 Super clears instead of 4–11 Missile grinds.
   - **`R173` Red Fish (`GigbkkRLxFM` 5.79s, `-1.13s` vs WR)**: Entering at `E>=115` skips both the PB and Zebbo farm.
3. **Four boss segments hold 88.9% of all RNG variance (top 3 alone hold 76.4%) — and our bot holds a structural advantage in all four:**
   - `W5 · Lower Norfair & Ridley` (**27.4%**), `W3 · Wrecked Ship & Gravity` (**25.2%**), `W8 · Tourian & Escape` (**23.8%**), and `W7 · Maridia & Draygon` (**12.6%**) dominate total per-room variance (`Σ σ²`). Unlike humans who eat random Phantoon/Ridley/Draygon/MB patterns and drop droughts, our rollout/lookahead bot can deterministically align RNG + scout drops to harvest Zeni's **top-decile / Gold splits** simultaneously!

## 1. 40:22 WR Luck & Sum-of-Best (SoB) Audit

### Methodology & Data Hygiene
- `zeni_ammo_ledger.csv` records the practice-ROM room-timer overlay (`rta_s`, **excluding door transitions**) across rows `R002–R202` for **28 ShinyZeni sub-41 Any% VODs**. Note that this corpus is already survivorship-selected for sub-41 pace, so human variance on *all* attempts is even wider.
- **Missing ticker OCR reads**: `40:22 WR` (`NmMx9s-77Qo`) has `194` observed room times and `7` missing reads (`R007, R087, R113, R131, R168, R189, R195`), most importantly **`R195` Mother Brain** (~243s). Below we report BOTH (a) exact apples-to-apples totals over the **194 WR-observed rows**, and (b) full **201-row normalized totals** (imputing WR's `R195` from `PRKD_WR_ROOMS.csv`: `(14,764f − 162f) / 60 = 243.37s`, and tiny deterministic missing rows with row median).
- **Ledger-vs-settled row pairs (`PRKD_WR_ROOMS.csv`)**: When comparing our banks (`prkd_v13_pass4_rows` / `W3-merged`) against `wr_f`, we apply the exact `v8_f − v8_ledger_f` settlement offset (`R073/74 ±30f`, `R086/87 ±446f`, `R089/90 ±48f`, `R202 −640f` boarding pose) so no row pair is misreported.

### Corpus-Wide Totals: Sum-of-Best (Golds) vs Percentiles vs 40:22 WR

| Scope | Sum of Min (SoB / Golds) | Sum of p25 | Sum of Median | **40:22 WR** | Sum of p75 | Sum of Max | WR − Median | WR − SoB (Hidden Gold) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **WR-observed rows (194/201)** | `1452.78s` | `1487.94s` | `1515.39s` | **`1519.19s`** | `1554.18s` | `1845.88s` | **`+3.80s`** | **`+66.41s`** (`+3,985f`) |
| **All 201 rows (R002–R202, WR R195 imputed)** | `1724.35s` | `1761.32s` | `1792.41s` | **`1793.48s`** | `1833.43s` | `2146.37s` | **`+1.07s`** | **`+69.13s`** (`+4,148f`) |
| *WR-observed excl. R053 & R122 (192 rows)* | `1355.05s` | — | `1399.13s` | **`1414.39s`** | — | — | **`+15.26s`** | **`+59.34s`** |

### Per-VOD Normalized Room-RTA Leaderboard & 7-Boss Breakdown

| VOD | Run Label | Norm Room RTA (201r) | Obs / Miss | R027 BT | R053 Phantoon | R122 Ridley | R142 Kraid | R158 Botwoon | R163 Draygon | R195 MB |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `NmMx9s-77Qo` | **40:22 WR** | **1793.48s** | 194/7 | 31.71s | 40.97s | 63.83s | 21.56s | 13.18s | 45.56s | ~243.37s |
| `ImFCWj415j4` | 40:46 (#70) | **1805.96s** | 193/8 | 31.80s | 46.36s | 62.58s | 20.63s | 13.23s | 44.71s | 246.28s |
| `dbDYK6db_uo` | 40:36 | **1806.17s** | 201/0 | 31.93s | 60.58s | 60.78s | 20.58s | 14.26s | 45.92s | 241.72s |
| `0sm2rKllXGg` | 40:45 (#63) | **1807.56s** | 197/4 | 31.65s | 40.92s | 68.90s | 21.22s | 14.98s | 48.40s | 246.59s |
| `GigbkkRLxFM` | 40:37 (#54) | **1807.78s** | 200/1 | 31.68s | 43.83s | 84.99s | 21.46s | 13.34s | 47.52s | 241.39s |
| `kAtr9cPRWQ4` | 40:41 (#52) | **1809.58s** | 200/1 | 31.55s | 50.45s | 67.59s | 21.13s | 13.38s | 44.68s | 244.41s |
| `9tjlsUxt__E` | 40:41 (#69) | **1810.91s** | 201/0 | 32.26s | 51.86s | 65.23s | 21.50s | 15.04s | 44.56s | 246.51s |
| `QQIYkIDfx-s` | 40:51 (#57) | **1810.97s** | 201/0 | 31.85s | 41.03s | 62.21s | 21.12s | 13.26s | 53.03s | 241.93s |
| `DaGTcalWMFQ` | 40:43 (#16) | **1812.33s** | 197/4 | 31.83s | 40.88s | 73.40s | 20.78s | 13.34s | 44.63s | 242.12s |
| `-0Z5D8DJmOg` | 40:43 (#78) | **1812.85s** | 196/5 | 31.61s | 51.68s | 68.09s | 20.67s | 14.79s | 45.23s | 245.41s |
| `2YkZrf-i4zU` | 40:48 (#86) | **1815.31s** | 197/4 | 35.66s | 51.86s | 63.05s | 20.82s | 14.29s | 56.66s | 246.98s |
| `kt4jb4tWI8o` | 40:44 (#33) | **1815.50s** | 201/0 | 31.76s | 51.71s | 57.11s | 21.33s | 14.98s | 44.88s | 251.97s |
| `8NafAkVwBo8` | 40:46 (#56) | **1815.72s** | 201/0 | 32.03s | 49.85s | 61.50s | 21.36s | 13.71s | 48.29s | 247.16s |
| `Xuwvx3DljqA` | 40:46 (#40) | **1816.04s** | 198/3 | 31.70s | 60.37s | 69.83s | 21.20s | 13.78s | 44.99s | 242.53s |
| `mfv4I90ZWL4` | 40:44 (#66) | **1816.18s** | 199/2 | 31.58s | 40.62s | 63.88s | 20.95s | 13.31s | 44.69s | 250.02s |
| `-ip4LDwDpeo` | 40:48 (#87) | **1817.20s** | 199/2 | 32.85s | 56.17s | 73.75s | 20.70s | 13.28s | 50.38s | 243.60s |
| `Q_JtbN15BuI` | 40:47 (#29) | **1817.30s** | 200/1 | 31.56s | 40.87s | 75.69s | 21.10s | 15.16s | 52.16s | 246.24s |
| `mJcJ21tzpm0` | 40:59 (#75) | **1818.04s** | 197/4 | 31.53s | 45.77s | 73.41s | 20.67s | — | 48.17s | 241.32s |
| `wAcNBWtRDv0` | 40:48 (#65) | **1818.30s** | 201/0 | 36.77s | 49.85s | 68.97s | 21.48s | 13.74s | 49.09s | 243.12s |
| `_hNRTBqbweQ` | 40:49 (#82) | **1821.12s** | 200/1 | 31.71s | 52.38s | 60.67s | 20.60s | 14.51s | 48.37s | 246.09s |
| `bf0S13p1cBA` | 40:45 (#39) | **1822.04s** | 198/3 | 36.34s | 47.14s | 68.67s | 21.33s | 15.27s | 48.09s | 245.94s |
| `BrtygvDbT_A` | 40:52 (#90) | **1825.33s** | 198/3 | 31.63s | 40.88s | 73.25s | 20.82s | 13.03s | 42.88s | 244.15s |
| `k_YR4THHWxE` | 40:52 (#92) | **1825.45s** | 200/1 | 31.70s | 55.97s | 77.14s | 20.70s | 13.64s | 48.74s | 246.22s |
| `xiWpM6f27O8` | 40:48 (#45) | **1825.81s** | 196/5 | 32.20s | 51.58s | 62.18s | 21.20s | 13.96s | 48.24s | 251.97s |
| `LtkdQ0GGi-M` | 40:58 (#85) | **1828.85s** | 196/5 | 31.68s | 63.16s | 63.10s | 21.35s | 13.64s | 41.96s | 241.88s |
| `jnaGcFwpS-w` | 40:45 (#26) | **1830.24s** | 200/1 | 31.65s | 51.96s | 61.68s | 21.31s | 15.66s | 44.64s | 256.25s |
| `oae_m30-cfI` | 40:43 (#27) | **1833.04s** | 199/2 | 33.63s | 45.99s | 61.28s | 20.93s | 13.44s | 44.88s | 264.65s |
| `svVsqDeNl_I` | 40:50 (#77) | **1843.89s** | 201/0 | 31.68s | 48.09s | 71.91s | 22.00s | 13.69s | 44.96s | 264.68s |

### Top 20 Rooms Where 40:22 WR Got Lucky RNG / God Splits (`WR − median` most negative)

> **Warning**: Chasing WR's exact single-tape time on these rooms without checking median or aligning RNG chases rare luck. Note that **`R195` Mother Brain** (missing from WR ledger OCR) also sits at **`~-2.72s` vs median** (`~243.37s` vs `246.09s`), which would rank **#3 overall**!

| Rank | Row | Room | WR | Median | **WR − Med** | Min (Gold) | Max | Std | WR Rank | W3 Gap vs WR |
|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | `R053` | Phantoon's Room | 40.97s | 49.85s | **`-8.88s`** | 40.62s | 63.16s | 6.51s | 6/28 | `+120f` |
| 2 | `R122` | Ridley's Room | 63.83s | 66.41s | **`-2.58s`** | 57.11s | 84.99s | 6.37s | 12/28 | `+108f` |
| 3 | `R118` | Wasteland | 13.79s | 14.46s | **`-0.68s`** | 13.76s | 17.17s | 0.81s | 2/28 | `+87f` |
| 4 | `R202` | Landing Site | 13.54s | 14.14s | **`-0.60s`** | 13.19s | 14.91s | 0.47s | 6/28 | `+54f` |
| 5 | `R158` | Botwoon's Room | 13.18s | 13.71s | **`-0.53s`** | 13.03s | 15.66s | 0.78s | 2/27 | `+559f` |
| 6 | `R132` | Bubble Mountain | 6.91s | 7.43s | **`-0.52s`** | 6.82s | 8.29s | 0.41s | 5/28 | `+60f` |
| 7 | `R060` | Pancakes and Wavers Room | 2.35s | 2.81s | **`-0.46s`** | 2.33s | 7.87s | 1.31s | 3/28 | `+10f` |
| 8 | `R082` | Hi Jump Energy Tank Room | 4.81s | 5.27s | **`-0.46s`** | 4.73s | 7.06s | 0.63s | 11/28 | `+45f` |
| 9 | `R009` | Magnet Stairs Room | 3.33s | 3.76s | **`-0.43s`** | 3.11s | 6.34s | 0.64s | 3/28 | `-25f` |
| 10 | `R127` | Red Kihunter Shaft | 15.61s | 15.88s | **`-0.27s`** | 14.96s | 17.19s | 0.67s | 10/28 | `+91f` |
| 11 | `R170` | Aqueduct | 3.68s | 3.91s | **`-0.23s`** | 3.68s | 4.76s | 0.28s | 1/28 | `+45f` |
| 12 | `R010` | Falling Tile Room | 2.18s | 2.40s | **`-0.22s`** | 2.15s | 3.18s | 0.32s | 3/28 | `+0f` |
| 13 | `R038` | Big Pink | 29.52s | 29.70s | **`-0.18s`** | 29.00s | 30.65s | 0.44s | 9/28 | `+9f` |
| 14 | `R163` | Draygon's Room | 45.56s | 45.74s | **`-0.18s`** | 41.96s | 56.66s | 3.24s | 14/28 | `+188f` |
| 15 | `R108` | Volcano Room | 7.37s | 7.48s | **`-0.11s`** | 7.32s | 8.17s | 0.17s | 4/26 | `+90f` |
| 16 | `R071` | Skree Boost Room | 2.40s | 2.50s | **`-0.10s`** | 2.40s | 2.61s | 0.06s | 1/28 | `+59f` |
| 17 | `R063` | Gravity Suit Room | 10.49s | 10.59s | **`-0.10s`** | 10.48s | 11.80s | 0.24s | 2/28 | `-7f` |
| 18 | `R109` | Kronic Boost Room | 4.84s | 4.93s | **`-0.09s`** | 4.84s | 6.99s | 0.62s | 1/28 | `+46f` |
| 19 | `R011` | Ceres Elevator Room | 4.53s | 4.61s | **`-0.08s`** | 4.50s | 4.88s | 0.09s | 2/28 | `-4f` |
| 20 | `R052` | Basement | 5.74s | 5.82s | **`-0.08s`** | 5.74s | 6.32s | 0.15s | 1/27 | `+226f` |

### Top 20 Rooms Where 40:22 WR Was Slower Than Zeni's Median (`WR > median`)

> Every room here is a **built-in handicap** inside the 40:22 WR tape — hitting merely *average* Zeni execution already beats WR!

| Rank | Row | Room | WR | Median | **WR − Med** | Min (Gold) | **WR − Min** | WR Rank | Fastest Non-WR VOD |
|---:|---:|---|---:|---:|---:|---:|---:|---:|---|
| 1 | `R185` | Metroid Room 1 | 10.77s | 8.52s | **`+2.25s`** | 7.67s | `+3.10s` | **27/28** | `GigbkkRLxFM` @2044.9s |
| 2 | `R159` | Botwoon Energy Tank Room | 17.54s | 15.82s | **`+1.72s`** | 15.71s | `+1.83s` | **25/28** | `DaGTcalWMFQ` @1744.5s |
| 3 | `R045` | Caterpillar Room | 17.85s | 16.33s | **`+1.52s`** | 16.11s | `+1.74s` | **28/28** | `BrtygvDbT_A` @516.0s |
| 4 | `R130` | Three Musketeers' Room | 11.58s | 10.21s | **`+1.37s`** | 9.30s | `+2.28s` | **23/28** | `GigbkkRLxFM` @1494.0s |
| 5 | `R100` | Bat Cave | 6.57s | 5.41s | **`+1.16s`** | 3.49s | `+3.08s` | **27/27** | `Xuwvx3DljqA` @1122.1s |
| 6 | `R086` | Ice Beam Snake Room | 4.28s | 3.36s | **`+0.92s`** | 3.29s | `+0.99s` | **25/28** | `oae_m30-cfI` @1002.6s |
| 7 | `R029` | Parlor and Alcatraz | 8.77s | 7.90s | **`+0.87s`** | 7.82s | `+0.95s` | **26/27** | `oae_m30-cfI` @334.9s |
| 8 | `R018` | Construction Zone | 3.63s | 2.85s | **`+0.78s`** | 2.78s | `+0.85s` | **26/27** | `kAtr9cPRWQ4` @197.8s |
| 9 | `R188` | Metroid Room 4 | 7.02s | 6.37s | **`+0.65s`** | 6.04s | `+0.98s` | **25/27** | `jnaGcFwpS-w` @2086.7s |
| 10 | `R129` | Lower Norfair Spring Ball Maze | 3.56s | 2.98s | **`+0.58s`** | 2.85s | `+0.71s` | **25/28** | `mJcJ21tzpm0` @1494.1s |
| 11 | `R055` | Wrecked Ship Main Shaft | 5.01s | 4.44s | **`+0.57s`** | 4.24s | `+0.77s` | **25/28** | `svVsqDeNl_I` @669.3s |
| 12 | `R041` | Red Tower | 7.77s | 7.22s | **`+0.55s`** | 7.06s | `+0.71s` | **18/26** | `mfv4I90ZWL4` @482.2s |
| 13 | `R148` | Warehouse Zeela Room | 5.31s | 4.79s | **`+0.52s`** | 4.66s | `+0.65s` | **23/28** | `k_YR4THHWxE` @1671.5s |
| 14 | `R142` | Kraid Room | 21.56s | 21.12s | **`+0.43s`** | 20.58s | `+0.98s` | **27/28** | `dbDYK6db_uo` @1603.3s |
| 15 | `R140` | Baby Kraid Room | 3.93s | 3.54s | **`+0.40s`** | 3.50s | `+0.43s` | **26/28** | `0sm2rKllXGg` @1587.0s |
| 16 | `R042` | Hellway | 3.31s | 2.95s | **`+0.36s`** | 2.86s | `+0.45s` | **16/28** | `GigbkkRLxFM` @491.0s |
| 17 | `R107` | Spiky Platforms Tunnel | 8.49s | 8.16s | **`+0.33s`** | 7.94s | `+0.55s` | **25/28** | `mfv4I90ZWL4` @1174.5s |
| 18 | `R043` | Caterpillar Room | 3.86s | 3.54s | **`+0.32s`** | 2.93s | `+0.93s` | **23/28** | `8NafAkVwBo8` @496.4s |
| 19 | `R124` | Plowerhouse Room | 3.71s | 3.39s | **`+0.32s`** | 3.28s | `+0.43s` | **27/28** | `_hNRTBqbweQ` @1441.0s |
| 20 | `R115` | The Worst Room In The Game | 11.25s | 10.94s | **`+0.31s`** | 10.65s | `+0.60s` | **19/26** | `svVsqDeNl_I` @1239.1s |

### Top 20 Rooms With Hidden Gold Time Below 40:22 WR (`WR − min` largest, ≥ 0.5s)

> These rooms prove where **non-WR Zeni VODs contain strictly faster strats or cleaner lines** than the 40:22 WR reference!

| Rank | Row | Room | WR | Zeni Gold (Min) | **Hidden Time (WR − Min)** | Median | WR Rank | Fastest VOD Clip | W3 Gap vs WR |
|---:|---:|---|---:|---:|---:|---:|---:|---|---:|
| 1 | `R122` | Ridley's Room | 63.83s | **57.11s** | **`+6.72s`** (`+403f`) | 66.41s | 12/28 | `kt4jb4tWI8o` @1352.0s | `+108f` |
| 2 | `R163` | Draygon's Room | 45.56s | **41.96s** | **`+3.60s`** (`+216f`) | 45.74s | 14/28 | `LtkdQ0GGi-M` @1810.9s | `+188f` |
| 3 | `R185` | Metroid Room 1 | 10.77s | **7.67s** | **`+3.10s`** (`+186f`) | 8.52s | 27/28 | `GigbkkRLxFM` @2044.9s | `-227f` |
| 4 | `R100` | Bat Cave | 6.57s | **3.49s** | **`+3.08s`** (`+185f`) | 5.41s | 27/27 | `Xuwvx3DljqA` @1122.1s | `+236f` |
| 5 | `R095` | Bubble Mountain | 6.99s | **4.39s** | **`+2.60s`** (`+156f`) | 7.05s | 10/28 | `-ip4LDwDpeo` @1064.6s | `+28f` |
| 6 | `R130` | Three Musketeers' Room | 11.58s | **9.30s** | **`+2.28s`** (`+137f`) | 10.21s | 23/28 | `GigbkkRLxFM` @1494.0s | `+275f` |
| 7 | `R159` | Botwoon Energy Tank Room | 17.54s | **15.71s** | **`+1.83s`** (`+110f`) | 15.82s | 25/28 | `DaGTcalWMFQ` @1744.5s | `-49f` |
| 8 | `R045` | Caterpillar Room | 17.85s | **16.11s** | **`+1.74s`** (`+104f`) | 16.33s | 28/28 | `BrtygvDbT_A` @516.0s | `-50f` |
| 9 | `R068` | Caterpillar Room | 12.65s | **11.08s** | **`+1.57s`** (`+94f`) | 12.72s | 10/28 | `mJcJ21tzpm0` @829.8s | `+16f` |
| 10 | `R187` | Metroid Room 3 | 8.07s | **6.54s** | **`+1.53s`** (`+92f`) | 7.91s | 19/28 | `svVsqDeNl_I` @2069.7s | `-78f` |
| 11 | `R146` | Baby Kraid Room | 3.58s | **2.18s** | **`+1.40s`** (`+84f`) | 3.58s | 5/28 | `mJcJ21tzpm0` @1654.9s | `+26f` |
| 12 | `R173` | Red Fish Room | 6.92s | **5.74s** | **`+1.18s`** (`+71f`) | 6.89s | 17/28 | `Q_JtbN15BuI` @1899.2s | `-63f` |
| 13 | `R086` | Ice Beam Snake Room | 4.28s | **3.29s** | **`+0.99s`** (`+59f`) | 3.36s | 25/28 | `oae_m30-cfI` @1002.6s | `-41f` |
| 14 | `R142` | Kraid Room | 21.56s | **20.58s** | **`+0.98s`** (`+59f`) | 21.12s | 27/28 | `dbDYK6db_uo` @1603.3s | `+2f` |
| 15 | `R188` | Metroid Room 4 | 7.02s | **6.04s** | **`+0.98s`** (`+59f`) | 6.37s | 25/27 | `jnaGcFwpS-w` @2086.7s | `-106f` |
| 16 | `R029` | Parlor and Alcatraz | 8.77s | **7.82s** | **`+0.95s`** (`+57f`) | 7.90s | 26/27 | `oae_m30-cfI` @334.9s | `-108f` |
| 17 | `R043` | Caterpillar Room | 3.86s | **2.93s** | **`+0.93s`** (`+56f`) | 3.54s | 23/28 | `8NafAkVwBo8` @496.4s | `-15f` |
| 18 | `R018` | Construction Zone | 3.63s | **2.78s** | **`+0.85s`** (`+51f`) | 2.85s | 26/27 | `kAtr9cPRWQ4` @197.8s | `-37f` |
| 19 | `R121` | Lower Norfair Farming Room | 8.20s | **7.35s** | **`+0.85s`** (`+51f`) | 8.20s | 14/28 | `kt4jb4tWI8o` @1341.9s | `-12f` |
| 20 | `R055` | Wrecked Ship Main Shaft | 5.01s | **4.24s** | **`+0.77s`** (`+46f`) | 4.44s | 25/28 | `svVsqDeNl_I` @669.3s | `-21f` |

## 2. High-Variance Room Decomposition (Top 40 Rooms by Std / Spread)

### Master Variance Summary Table

| Row | Room | n | Min | p25 | Med | p75 | Max | **Std** | **Spread** | WR (WR−Med) | P4 / W3 Gap | Primary Variance Mechanism |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---|
| `R053` | Phantoon's Room | 28 | 40.62 | 43.13 | 49.85 | 51.88 | 63.16 | **6.51s** | 22.54s | 40.97s (-8.88s) | `+55` / `+120f` | Boss Pattern RNG (Primary Run Variance Driver) + Death Drop RNG |
| `R122` | Ridley's Room | 28 | 57.11 | 62.20 | 66.41 | 72.25 | 84.99 | **6.37s** | 27.88s | 63.83s (-2.58s) | `+265` / `+108f` | Boss Pattern RNG + Entry-Stock-Gated DPS (PB=5 & S=10!) |
| `R195` | Mother Brain Room | 27 | 241.32 | 242.82 | 246.09 | 247.07 | 264.68 | **6.21s** | 23.36s | ~243.37s (-2.72s)* | `-141` / `-101f` | Boss Pattern RNG (Mother Brain Phase 1/2 Rings, Rinkas, Turrets) |
| `R163` | Draygon's Room | 28 | 41.96 | 44.70 | 45.74 | 48.38 | 56.66 | **3.24s** | 14.70s | 45.56s (-0.18s) | `+189` / `+188f` | Boss Pattern RNG + Alternate 2-PB Quick-Kill Branch (Draygon) |
| `R110` | Lava Dive Room | 28 | 6.74 | 6.80 | 6.87 | 6.94 | 15.82 | **2.00s** | 9.08s | 6.96s (+0.09s) | `+23` / `+23f` | Execution / Enemy RNG |
| `R161` | Colosseum | 27 | 5.81 | 5.82 | 5.84 | 6.13 | 16.19 | **1.99s** | 10.38s | 5.87s (+0.03s) | `-5` / `-5f` | Execution Error (Colosseum Climb / Shinespark) |
| `R173` | Red Fish Room | 28 | 5.74 | 6.71 | 6.89 | 6.95 | 15.98 | **1.90s** | 10.24s | 6.92s (+0.03s) | `+385` / `-63f` | Entry-Stock-Gated Emergency Farm (Post-Draygon HP!) |
| `R048` | The Moat | 28 | 9.50 | 9.52 | 9.53 | 9.55 | 16.49 | **1.69s** | 6.99s | 9.53s (+0.00s) | `+6` / `+7f` | Execution / Enemy RNG |
| `R159` | Botwoon Energy Tank Room | 28 | 15.71 | 15.77 | 15.82 | 16.30 | 23.51 | **1.62s** | 7.80s | 17.54s (+1.72s) | `-35` / `-49f` | Execution / Enemy RNG |
| `R126` | Wasteland | 28 | 11.95 | 12.16 | 12.23 | 12.96 | 19.53 | **1.53s** | 7.58s | 12.18s (-0.05s) | `+173` / `+146f` | Movement Execution / Enemy Hit (Wasteland Return) |
| `R095` | Bubble Mountain | 28 | 4.39 | 6.90 | 7.05 | 7.79 | 12.18 | **1.46s** | 7.79s | 6.99s (-0.06s) | `+28` / `+28f` | Entry-Stock-Gated Branch (Bubble Mountain Super Farm Skip!) |
| `R027` | Bomb Torizo Room | 28 | 31.53 | 31.65 | 31.71 | 32.07 | 36.77 | **1.46s** | 5.24s | 31.71s (+0.00s) | `+76` / `+27f` | Boss Pattern RNG + Missile Drop RNG |
| `R060` | Pancakes and Wavers Room | 28 | 2.33 | 2.68 | 2.81 | 2.92 | 7.87 | **1.31s** | 5.54s | 2.35s (-0.46s) | `+13` / `+10f` | Entry-Stock-Gated Emergency Farm + Waver Drop RNG |
| `R057` | Wrecked Ship Main Shaft | 28 | 12.70 | 13.00 | 13.13 | 13.38 | 18.95 | **1.22s** | 6.25s | 13.38s (+0.25s) | `+59` / `+27f` | Execution / Enemy RNG |
| `R130` | Three Musketeers' Room | 28 | 9.30 | 9.47 | 10.21 | 11.38 | 12.73 | **1.13s** | 3.43s | 11.58s (+1.37s) | `+275` / `+275f` | Kihunter Pattern RNG / Hit Count (Three Musketeers) |
| `R194` | Rinka Shaft | 28 | 16.41 | 16.63 | 16.77 | 17.29 | 20.33 | **1.06s** | 3.92s | 17.02s (+0.25s) | `+39` / `+39f` | Rinka RNG + Pre-MB Setup (Rinka Shaft / Zebetite Approach) |
| `R121` | Lower Norfair Farming Room | 28 | 7.35 | 7.60 | 8.20 | 8.29 | 11.08 | **1.06s** | 3.73s | 8.20s (+0.00s) | `+73` / `-12f` | Drop RNG + Lava/Zebbo Execution (Pre-Ridley Farm) |
| `R069` | Hellway | 28 | 2.90 | 2.93 | 2.95 | 2.96 | 8.42 | **1.04s** | 5.52s | 2.95s (+0.00s) | `-14` / `-14f` | Execution Error / Low-E Recovery |
| `R153` | Fish Tank | 28 | 2.23 | 2.27 | 2.30 | 2.38 | 7.44 | **1.04s** | 5.21s | 2.43s (+0.13s) | `+62` / `+62f` | Execution Error (Fish Tank Shinespark / Speed Carry) |
| `R187` | Metroid Room 3 | 28 | 6.54 | 7.58 | 7.91 | 8.11 | 10.55 | **1.03s** | 4.01s | 8.07s (+0.16s) | `-91` / `-78f` | Entry-Stock-Gated Super vs Missile Clear + Metroid RNG (Metroid 3) |
| `R179` | Parlor and Alcatraz | 28 | 3.18 | 3.21 | 3.23 | 3.96 | 7.14 | **1.03s** | 3.96s | 3.18s (-0.05s) | `-2` / `+197f` | Movement Execution / Ship-Skip Setup (Parlor Return) |
| `R058` | Attic | 28 | 9.09 | 9.27 | 9.38 | 10.29 | 13.88 | **1.00s** | 4.79s | 9.67s (+0.29s) | `+240` / `+102f` | Enemy RNG / Movement Execution + PB-Opener |
| `R185` | Metroid Room 1 | 28 | 7.67 | 7.90 | 8.52 | 8.87 | 11.70 | **1.00s** | 4.03s | 10.77s (+2.25s) | `-244` / `-227f` | Metroid Pattern / Grab RNG + Super Usage |
| `R148` | Warehouse Zeela Room | 28 | 4.66 | 4.75 | 4.79 | 5.24 | 8.94 | **0.97s** | 4.28s | 5.31s (+0.52s) | `-4` / `-4f` | Execution / Enemy RNG |
| `R157` | Botwoon Hallway | 27 | 5.06 | 5.11 | 5.19 | 5.23 | 10.03 | **0.96s** | 4.97s | 5.19s (+0.00s) | `+44` / `+48f` | Execution / Enemy RNG |
| `R100` | Bat Cave | 27 | 3.49 | 4.73 | 5.41 | 6.38 | 6.57 | **0.91s** | 3.08s | 6.57s (+1.16s) | `+114` / `+236f` | Entry-Stock-Gated Farm + Gamet Drop RNG |
| `R147` | Warehouse Kihunter Room | 28 | 2.90 | 2.98 | 3.09 | 3.57 | 6.72 | **0.89s** | 3.82s | 3.11s (+0.02s) | `-36` / `-36f` | Execution Error / Kihunter Clip |
| `R118` | Wasteland | 28 | 13.76 | 14.26 | 14.46 | 15.36 | 17.17 | **0.81s** | 3.41s | 13.79s (-0.68s) | `+86` / `+87f` | Risk-Reward Damage Boost / Enemy RNG (Wasteland Down) |
| `R158` | Botwoon's Room | 27 | 13.03 | 13.34 | 13.71 | 14.65 | 15.66 | **0.78s** | 2.63s | 13.18s (-0.53s) | `+732` / `+559f` | Boss Pattern RNG + Post-Kill Drop Collection (Botwoon) |
| `R186` | Metroid Room 2 | 28 | 3.29 | 3.38 | 3.45 | 3.78 | 6.59 | **0.77s** | 3.30s | 3.43s (-0.02s) | `+5` / `+76f` | Entry-Stock-Gated Missile vs Screw/Beam Clear (Metroid 2) |
| `R115` | The Worst Room In The Game | 26 | 10.65 | 10.83 | 10.94 | 11.29 | 14.03 | **0.74s** | 3.38s | 11.25s (+0.31s) | `+91` / `+108f` | Movement / Enemy RNG (Worst Room Climb) |
| `R068` | Caterpillar Room | 28 | 11.08 | 11.93 | 12.72 | 12.90 | 13.31 | **0.73s** | 2.23s | 12.65s (-0.07s) | `+16` / `+16f` | Entry-Stock-Gated Branch (Cacatac Super Farm Skip) |
| `R131` | Single Chamber | 26 | 11.30 | 11.39 | 11.57 | 12.71 | 13.36 | **0.70s** | 2.06s | N/A | `+84` / `+84f` | Risk-Reward Damage Boost vs Safe Drop Collection |
| `R128` | Lower Norfair Fireflea Room | 28 | 6.30 | 6.53 | 6.59 | 6.83 | 9.63 | **0.68s** | 3.33s | 6.72s (+0.13s) | `+91` / `+138f` | Movement Execution / Fireflea-Boulder Timing |
| `R127` | Red Kihunter Shaft | 28 | 14.96 | 15.35 | 15.88 | 16.43 | 17.19 | **0.67s** | 2.23s | 15.61s (-0.27s) | `+512` / `+91f` | Movement Execution / Kihunter RNG (Red Kihunter Shaft Up) |
| `R109` | Kronic Boost Room | 28 | 4.84 | 4.89 | 4.93 | 5.73 | 6.99 | **0.62s** | 2.15s | 4.84s (-0.09s) | `+37` / `+46f` | Entry-Stock-Gated Branch (PB=2 vs PB>=3 Viola Farm) |
| `R066` | Crateria Kihunter Room | 26 | 5.29 | 5.35 | 5.42 | 5.58 | 7.35 | **0.57s** | 2.06s | 5.42s (+0.00s) | `+130` / `+130f` | Entry-Stock-Gated Branch (PB/E Drop Pickup) + Enemy Hit |
| `R070` | Red Tower | 28 | 9.97 | 10.07 | 10.09 | 10.18 | 12.31 | **0.53s** | 2.34s | 10.08s (-0.01s) | `+65` / `+65f` | Entry-Stock-Gated Emergency PB Farm + Movement Error |
| `R043` | Caterpillar Room | 28 | 2.93 | 2.96 | 3.54 | 3.84 | 4.34 | **0.47s** | 1.41s | 3.86s (+0.32s) | `-15` / `-15f` | Execution / Enemy Hit (Descent into Alpha PB) |
| `R035` | Early Supers Room | 27 | 15.06 | 15.08 | 15.13 | 15.14 | 16.89 | **0.35s** | 1.83s | 15.08s (-0.05s) | `+112` / `+39f` | Execution Error / Drop RNG (Mockball + Flyer) |

### Detailed Room-by-Room Decomposition (3 Fastest vs 3 Slowest + WR)

#### `R053` Phantoon's Room — `std=6.51s`, `spread=22.54s` (40.62s–63.16s, med `49.85s`)
- **WR `40.97s` (`-8.88s` vs med, rank `6/28`)** · Bank gap vs WR: `pass4 +55f` → `W3 +120f`
- **Mechanism:** *Boss Pattern RNG (Primary Run Variance Driver) + Death Drop RNG* — Strictly quantized by Phantoon's 2-round pattern RNG: 4/14 runs hit the god fast-fast pattern (40.62–40.97s, 19M+1S, 80 dmg, kill at ~24.6s) — including 40:22 WR (40.97s, **-7.44s vs median!**). Mid patterns take 43.8–46.4s, slow-mid 50.5–51.9s, and slow-slow 56.0–60.6s (+15–20s!). Critically, WR suffered the **worst Super-drop RNG in the corpus** (`got_S=0`, exiting `S=1` vs median `S=4`), triggering a ~6s downstream Super-starvation cascade across R068/R095/R100.
- **Non-WR / Alternate Strat:** Look at `mfv4I90ZWL4` (40.62s, exit `191/6/4/3`) and `BrtygvDbT_A` (40.88s, exit `147/6/4/5`) — BOTH match WR's fast-fast kill AND exit with `S=4`! Our bot can align R052 RNG for fast-fast AND scout death drops for `S>=4, PB>=4`.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `mfv4I90ZWL4` | `40.62s` | `141/13/1/1` | `191/6/4/3` | `19/1/0` | `130/12/4/2` | 80 | `17.7:sp_M 17.9:sp_M 18.0:dmg(-40) 18.5:sp_M 18.7:sp_M 19.7:dmg(-40) 20.4:small_Ex1(+5) …` |
| FAST | `Q_JtbN15BuI` | `40.87s` | `137/11/1/2` | `92/6/4/5` | `19/1/0` | `35/14/4/3` | 80 | `17.6:sp_M 17.8:sp_M 18.0:dmg(-40) 18.4:sp_M 18.6:sp_M 19.8:dmg(-40) 21.8:drop_Mx4 sp_M×…` |
| FAST | `BrtygvDbT_A` | `40.88s` | `157/13/1/1` | `147/6/4/5` | `19/1/0` | `70/12/4/4` | 80 | `17.6:sp_M 17.8:sp_M 18.0:dmg(-40) 18.4:sp_M 18.6:sp_M 19.3:drop_Mx1 19.6:big_Ex1(+20) 1…` |
| SLOW | `Xuwvx3DljqA` | `60.37s` | `137/11/1/2` | `167/15/4/5` | `20/1/0` | `110/24/4/3` | 80 | `18.6:drop_Mx1 20.3:drop_Mx1 sp_M×4(20.7-28.5s) 28.7:dmg(-40) 29.2:sp_M 29.4:sp_M 29.8:b…` |
| SLOW | `dbDYK6db_uo` | `60.58s` | `121/13/1/2` | `199/9/4/3` | `30/1/0` | `118/26/4/1` | 40 | `18.8:drop_Mx1 18.9:big_Ex1(+20) 19.0:sp_M 20.4:drop_M+1 20.6:sp_M 22.2:sp_M 22.9:drop_M…` |
| SLOW | `LtkdQ0GGi-M` | `63.16s` | `152/9/2/1` | `107/8/3/5` | `20/1/0` | `75/19/2/4` | 120 | `22.5:big_Ex1(+20) 22.8:small_Ex1(+5) 23.0:drop_Mx1 27.1:drop_Mx1 28.2:sp_M 28.4:sp_M 28…` |
| ★WR | `NmMx9s-77Qo` | `40.97s` | `152/13/2/1` | `192/0/1/4` | `19/1/0` | `120/6/0/3` | 80 | `17.7:sp_M 17.9:sp_M 18.1:dmg(-40) 18.6:sp_M 18.7:sp_M 19.9:dmg(-40) 20.3:drop_Mx1 20.6:…` |

#### `R122` Ridley's Room — `std=6.37s`, `spread=27.88s` (57.11s–84.99s, med `66.41s`)
- **WR `63.83s` (`-2.58s` vs med, rank `12/28`)** · Bank gap vs WR: `pass4 +265f` → `W3 +108f`
- **Mechanism:** *Boss Pattern RNG + Entry-Stock-Gated DPS (PB=5 & S=10!)* — **#1 highest-std room in the entire game (`std=6.94s`, `spread=24.21s`: 60.78s to 84.99s!)**. Driven by TWO coupled factors: (1) **Entry stock**: entering with **`S=10` averages `63.21s` vs `S<10` averaging `70.92s` (+7.71s!)**, and all 6 runs spending **5 PBs** finish in 60.78–65.23s (med 62.8s); (2) **Ridley AI/pogo RNG**: when Ridley breaks the PB loop after 2 PBs (`-0Z5D8DJmOg` 68.1s, `k_YR4THHWxE` 77.1s, `GigbkkRLxFM` 85.0s), fight time explodes by +10–24s and damage jumps to 170–210.
- **Non-WR / Alternate Strat:** **MAJOR NON-WR STRAT**: 40:22 WR (`63.83s`, -2.58s vs med) only had **`PB=4`**! Three non-WR VODs with **`S=10, PB=5`** (`dbDYK6db_uo` **60.78s**, `oae_m30-cfI` **61.28s**, `ImFCWj415j4` **62.58s**) beat WR by **1.25–3.05s (`-75f` to `-183f`)**!

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `kt4jb4tWI8o` | `57.11s` | `243/20/10/5` | `208/12/1/4` | `18/10/5` | `85/10/1/4` | 120 | `4.9:sp_PB sp_M×10(7.5-9.0s) 11.3:dmg(-40) 11.6:sp_PB 14.2:sp_PB 15.3:sp_S 17.5:sp_PB 18…` |
| FAST | `_hNRTBqbweQ` | `60.67s` | `239/20/9/5` | `174/6/4/2` | `18/9/5` | `95/4/4/2` | 160 | `4.9:sp_PB sp_M×9(7.6-9.1s) 11.5:sp_PB 11.8:dmg(-40) 14.1:sp_PB 15.3:sp_S 17.5:sp_PB 18.…` |
| FAST | `dbDYK6db_uo` | `60.78s` | `268/20/10/5` | `193/8/4/2` | `18/10/5` | `35/6/4/2` | 110 | `4.9:sp_PB sp_M×11(7.6-9.3s) 11.4:dmg(-40) 11.7:sp_PB 14.4:sp_PB 15.5:sp_S 17.7:sp_PB 18…` |
| SLOW | `Q_JtbN15BuI` | `75.69s` | `260/15/9/5` | `280/4/0/5` | `15/9/2` | `100/4/0/2` | 80 | `4.9:sp_PB sp_M×10(7.6-9.1s) 11.3:dmg(-40) 11.5:sp_PB sp_M×5(13.8-14.4s) sp_S×9(15.0-18.…` |
| SLOW | `k_YR4THHWxE` | `77.14s` | `277/20/7/5` | `162/6/4/5` | `20/7/2` | `55/6/4/2` | 170 | `5.0:sp_PB sp_M×9(7.6-9.1s) 11.3:dmg(-40) 11.6:sp_PB sp_M×11(13.9-15.8s) sp_S×7(16.0-18.…` |
| SLOW | `GigbkkRLxFM` | `84.99s` | `280/20/9/5` | `205/2/4/5` | `20/9/2` | `135/2/4/2` | 210 | `4.8:sp_PB sp_M×11(7.4-9.2s) 11.2:dmg(-40) 11.6:sp_PB 14.9:dmg(-40) sp_M×9(22.2-24.2s) s…` |
| ★WR | `NmMx9s-77Qo` | `63.83s` | `211/20/10/4` | `196/6/3/2` | `18/10/4` | `80/4/3/2` | 95 | `5.0:sp_PB sp_M×10(7.7-9.2s) 11.6:sp_PB 11.9:dmg(-40) 14.3:sp_PB 17.6:sp_PB 18.4:sp_S 24…` |

#### `R195` Mother Brain Room — `std=6.21s`, `spread=23.36s` (241.32s–264.68s, med `246.09s`)
- **WR missing in ledger (`~243.37s` est from WR CSV)** · Bank gap vs WR: `pass4 -141f` → `W3 -101f`
- **Mechanism:** *Boss Pattern RNG (Mother Brain Phase 1/2 Rings, Rinkas, Turrets)* — Second largest absolute spread (`241.39–264.65s`, `spread=23.26s`, `std=6.10s`, med `245.84s` across 12 ledger-observed runs; WR missing from ledger OCR but `PRKD_WR_ROOMS.csv` `14,764f - 162f = 243.37s`, i.e., **~-2.47s luckier than median!**). Variance comes from Zebetite cycle execution, MB2 ketchup/bomb-drop/ring RNG, and post-hyper survival.
- **Non-WR / Alternate Strat:** `GigbkkRLxFM` (**241.39s**) and `dbDYK6db_uo` (**241.72s**) beat even WR's ~243.4s by ~2.0s! Lookahead/RNG control during MB1+MB2 is a pure bot advantage.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `mJcJ21tzpm0` | `241.32s` | `369/20/7/5` | `399/0/0/0` | `20/7/5` | `340/0/0/0` | 310 | `3.9:dmg(-10) sp_M×18(11.7-15.2s) sp_S×6(15.6-17.3s) 24.3:sp_M 24.5:sp_M 38.3:sp_S 113.3…` |
| FAST | `GigbkkRLxFM` | `241.39s` | `369/20/7/5` | `339/0/0/0` | `20/7/5` | `340/0/0/0` | 370 | `3.7:dmg(-10) sp_M×18(11.9-15.2s) sp_S×6(15.7-17.3s) 24.1:sp_M 24.3:sp_M 38.2:sp_S 115.3…` |
| FAST | `dbDYK6db_uo` | `241.72s` | `369/20/7/5` | `359/0/0/0` | `20/7/5` | `340/0/0/0` | 350 | `3.7:dmg(-10) sp_M×18(11.7-14.9s) sp_S×6(15.4-17.1s) 24.3:sp_M 24.5:sp_M 38.0:sp_S 112.8…` |
| SLOW | `jnaGcFwpS-w` | `256.25s` | `369/20/7/5` | `399/0/0/0` | `20/7/5` | `340/0/0/0` | 310 | `3.7:dmg(-10) sp_M×18(11.4-14.6s) sp_S×7(15.0-18.3s) 25.6:sp_M 25.8:sp_M 117.3:sp_PB 122…` |
| SLOW | `oae_m30-cfI` | `264.65s` | `369/20/7/5` | `399/0/0/0` | `20/7/5` | `360/0/0/0` | 330 | `3.8:dmg(-10) sp_M×19(11.6-15.1s) sp_S×6(15.5-17.2s) 23.5:sp_M 38.2:sp_S 47.2:dmg(-20) 1…` |
| SLOW | `svVsqDeNl_I` | `264.68s` | `369/20/7/5` | `399/0/0/0` | `20/7/5` | `360/0/0/0` | 330 | `3.9:dmg(-10) sp_M×18(12.1-15.4s) sp_S×6(15.8-17.5s) 26.3:sp_M 26.4:sp_M 38.5:sp_S 80.9:…` |

#### `R163` Draygon's Room — `std=3.24s`, `spread=14.70s` (41.96s–56.66s, med `45.74s`)
- **WR `45.56s` (`-0.18s` vs med, rank `14/28`)** · Bank gap vs WR: `pass4 +189f` → `W3 +188f`
- **Mechanism:** *Boss Pattern RNG + Alternate 2-PB Quick-Kill Branch (Draygon)* — Two distinct fight profiles appear across the 14 runs! Standard 1-PB shinespark (`9tjlsUxt__E` 44.56s, WR `45.56s`, med `45.39s`) fires 9M -> 1 PB at 22.4s -> `-24` at 29.5s -> 5–6M belly volley at 33.5–35.9s -> shinespark finish (`44.5–45.6s`). When Draygon swoops/grabs early (`-57` at 29.5s), Zeni shifts to a **multi-PB line** (`32.6–32.8s` PB): on `BrtygvDbT_A` (**42.88s**, 2 PBs, only 9M!), it lands an early `-64` kill **2.68s faster than WR**; when it fails (`-ip4LDwDpeo` 50.38s, `2YkZrf-i4zU` 56.66s, 3 PBs), it costs +5–11s!
- **Non-WR / Alternate Strat:** **MAJOR NON-WR STRAT**: `BrtygvDbT_A` (**42.88s**, `sp=9/0/2`, **-2.68s vs WR**) skips the entire 33.5–35.9s 6-Missile volley! Worth auditing via `vod_trace` to see if our bot can deterministically trigger that early 2-PB kill!

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `LtkdQ0GGi-M` | `41.96s` | `272/20/6/4` | `183/11/6/2` | `9/0/2` | `0/0/0/0` | 89 | `sp_M×9(4.1-8.5s) 22.4:sp_PB 29.5:dmg(-57) 32.7:sp_PB 34.1:dmg(-26) 38.6:dmg(-4) 40.1:dm…` |
| FAST | `BrtygvDbT_A` | `42.88s` | `272/15/1/5` | `141/6/1/3` | `9/0/2` | `0/0/0/0` | 131 | `sp_M×9(4.2-8.8s) 22.4:sp_PB 29.5:dmg(-57) 32.8:sp_PB 34.2:dmg(-64) 38.2:dmg(-4) 40.6:dm…` |
| FAST | `9tjlsUxt__E` | `44.56s` | `272/19/4/4` | `151/4/4/3` | `15/0/1` | `0/0/0/0` | 121 | `sp_M×9(4.2-8.7s) 22.4:sp_PB 29.5:dmg(-20) sp_M×6(34.6-35.9s) 36.1:dmg(-40) 37.0:dmg(-55…` |
| SLOW | `Q_JtbN15BuI` | `52.16s` | `272/12/3/5` | `176/2/3/5` | `12/2/1` | `20/2/2/1` | 116 | `sp_M×6(4.1-5.5s) 8.0:dmg(-32) 9.2:sp_S 22.3:sp_PB 29.5:dmg(-26) sp_M×6(33.2-34.1s) 37.8…` |
| SLOW | `QQIYkIDfx-s` | `53.03s` | `272/20/2/5` | `217/6/4/5` | `16/0/1` | `40/2/2/1` | 95 | `sp_M×9(4.1-9.0s) 22.4:sp_PB 29.7:dmg(-64) sp_M×7(33.4-37.9s) 39.1:dmg(-17) dmg(-4)×3(43…` |
| SLOW | `2YkZrf-i4zU` | `56.66s` | `272/14/1/5` | `304/9/5/4` | `13/0/3` | `125/8/4/2` | 93 | `sp_M×9(4.2-8.4s) 22.4:sp_PB 29.5:dmg(-57) 32.7:sp_PB 33.4:sp_PB 37.1:drop_Mx1 37.2:dmg(…` |
| ★WR | `NmMx9s-77Qo` | `45.56s` | `272/20/3/5` | `179/6/3/4` | `14/0/1` | `0/0/0/0` | 93 | `sp_M×9(4.1-9.6s) 22.4:sp_PB 29.7:dmg(-25) sp_M×5(33.5-34.1s) 37.0:dmg(-54) 40.2:dmg(-4)…` |

#### `R110` Lava Dive Room — `std=2.00s`, `spread=9.08s` (6.74s–15.82s, med `6.87s`)
- **WR `6.96s` (`+0.09s` vs med, rank `24/28`)** · Bank gap vs WR: `pass4 +23f` → `W3 +23f`

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `LtkdQ0GGi-M` | `6.74s` | `263/20/6/5` | `179/20/6/5` | `0/0/0` | `0/0/0/0` | 84 | `3.5:dmg(-50) 5.6:dmg(-34)` |
| FAST | `-ip4LDwDpeo` | `6.76s` | `263/16/5/5` | `180/16/5/5` | `0/0/0` | `0/0/0/0` | 83 | `3.5:dmg(-50) 5.6:dmg(-33)` |
| FAST | `svVsqDeNl_I` | `6.76s` | `253/16/6/5` | `170/16/6/5` | `0/0/0` | `0/0/0/0` | 83 | `3.5:dmg(-50) 5.6:dmg(-33)` |
| SLOW | `DaGTcalWMFQ` | `7.07s` | `268/15/5/5` | `184/15/5/5` | `0/0/0` | `0/0/0/0` | 84 | `3.6:dmg(-50) 5.8:dmg(-34)` |
| SLOW | `_hNRTBqbweQ` | `12.78s` | `251/20/6/4` | `132/20/6/4` | `0/0/0` | `0/0/0/0` | 119 | `3.4:dmg(-50) 10.4:dmg(-69)` |
| SLOW | `mJcJ21tzpm0` | `15.82s` | `266/18/7/4` | `144/18/7/4` | `0/0/0` | `0/0/0/0` | 122 | `3.4:dmg(-50) 14.0:dmg(-72)` |
| ★WR | `NmMx9s-77Qo` | `6.96s` | `263/20/6/4` | `179/20/6/4` | `0/0/0` | `0/0/0/0` | 84 | `3.6:dmg(-50) 5.8:dmg(-34)` |

#### `R161` Colosseum — `std=1.99s`, `spread=10.38s` (5.81s–16.19s, med `5.84s`)
- **WR `5.87s` (`+0.03s` vs med, rank `18/27`)** · Bank gap vs WR: `pass4 -5f` → `W3 -5f`
- **Mechanism:** *Execution Error (Colosseum Climb / Shinespark)* — 12/14 runs are virtually identical at **5.81–5.87s** (taking `-127` lava/spark damage and spending 1 Super at 7.5s). Only one outlier (`kAtr9cPRWQ4`, 16.19s, +10.34s!) missed the spark/climb entirely.
- **Non-WR / Alternate Strat:** Effectively a **deterministic 5.81s room** (IQR = 0.04s!) — high std is purely from 1 human fail.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `-0Z5D8DJmOg` | `5.81s` | `399/14/5/5` | `272/14/4/5` | `0/1/0` | `0/0/0/0` | 127 | `6.2:dmg(-127) 7.6:sp_S` |
| FAST | `oae_m30-cfI` | `5.81s` | `399/13/4/5` | `272/13/3/5` | `0/1/0` | `0/0/0/0` | 127 | `6.0:dmg(-127) 7.5:sp_S` |
| FAST | `mfv4I90ZWL4` | `5.81s` | `399/20/7/3` | `272/20/6/3` | `0/1/0` | `0/0/0/0` | 127 | `6.2:dmg(-127) 7.6:sp_S` |
| SLOW | `_hNRTBqbweQ` | `6.42s` | `399/20/5/5` | `291/20/4/5` | `0/1/0` | `20/0/0/0` | 128 | `6.2:dmg(-128) 7.3:big_Ex1(+20) 8.3:sp_S` |
| SLOW | `xiWpM6f27O8` | `7.02s` | `399/10/4/4` | `291/10/3/4` | `0/1/0` | `20/0/0/0` | 128 | `6.2:dmg(-128) 7.6:sp_S 9.0:big_Ex1(+20)` |
| SLOW | `kAtr9cPRWQ4` | `16.19s` | `399/17/4/5` | `346/17/3/5` | `0/1/0` | `0/0/0/0` | 53 | `3.1:dmg(-23) 11.1:dmg(-15) 14.3:dmg(-15) 18.1:sp_S` |
| ★WR | `NmMx9s-77Qo` | `5.87s` | `399/20/5/5` | `272/20/4/5` | `0/1/0` | `0/0/0/0` | 127 | `5.3:dmg(-127) 6.7:sp_S` |

#### `R173` Red Fish Room — `std=1.90s`, `spread=10.24s` (5.74s–15.98s, med `6.89s`)
- **WR `6.92s` (`+0.03s` vs med, rank `17/28`)** · Bank gap vs WR: `pass4 +385f` → `W3 -63f`
- **Mechanism:** *Entry-Stock-Gated Emergency Farm (Post-Draygon HP!)* — Directly gated by Draygon + Everest exit HP! Entering at **`E>=115`** (`GigbkkRLxFM` 5.79s, `2YkZrf-i4zU`/`k_YR4THHWxE` 6.71s) spends **0 PB**; entering at `E=66–94` (WR 6.92s) spends **1 PB** for a quick Zebbo refill; entering critically low at **`E=34`** (`BrtygvDbT_A`) forces a **9-second emergency Zebbo farm** (`+180E +3S`, 15.98s!).
- **Non-WR / Alternate Strat:** **NON-WR STRAT**: `GigbkkRLxFM` (**5.79s**, enters `E=139`, 0 PB, 0 farm) beats WR by **1.13s** — and our Wave 3 `R173 586f` already beats WR by `-63f`!

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `Q_JtbN15BuI` | `5.74s` | `63/2/4/5` | `63/2/4/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `xiWpM6f27O8` | `5.74s` | `73/10/3/5` | `73/10/3/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `GigbkkRLxFM` | `5.79s` | `139/6/3/4` | `139/6/3/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `DaGTcalWMFQ` | `7.34s` | `53/0/2/2` | `88/0/3/1` | `0/0/1` | `40/0/1/0` | 5 | `5.7:sp_PB 7.4:dmg(-5) 8.4:big_Ex2(+40) 8.4:drop_Sx1` |
| SLOW | `mJcJ21tzpm0` | `9.80s` | `59/4/1/5` | `114/4/4/4` | `0/0/1` | `60/0/3/0` | 5 | `5.6:sp_PB 7.2:dmg(-5) 9.6:big_Ex3(+60) 10.9:drop_Sx3` |
| SLOW | `BrtygvDbT_A` | `15.98s` | `34/6/1/3` | `209/6/4/2` | `0/0/1` | `180/0/3/0` | 5 | `5.7:sp_PB 7.3:dmg(-5) 9.7:big_Ex3(+60) 12.4:big_Ex3(+60) 13.6:big_Ex2(+40) 13.6:drop_Sx…` |
| ★WR | `NmMx9s-77Qo` | `6.92s` | `66/8/3/4` | `81/8/5/3` | `0/0/1` | `20/0/2/0` | 5 | `5.9:sp_PB 7.5:dmg(-5) 8.5:big_Ex1(+20) 8.5:drop_Sx2` |

#### `R048` The Moat — `std=1.69s`, `spread=6.99s` (9.50s–16.49s, med `9.53s`)
- **WR `9.53s` (`+0.00s` vs med, rank `12/28`)** · Bank gap vs WR: `pass4 +6f` → `W3 +7f`

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `9tjlsUxt__E` | `9.50s` | `157/8/5/1` | `157/13/5/1` | `0/0/0` | `0/5/0/0` | 0 | `9.8:M_plus_5` |
| FAST | `-ip4LDwDpeo` | `9.50s` | `137/8/5/2` | `137/13/5/2` | `0/0/0` | `0/5/0/0` | 0 | `9.9:M_plus_5` |
| FAST | `GigbkkRLxFM` | `9.52s` | `157/8/4/1` | `157/13/4/1` | `0/0/0` | `0/5/0/0` | 0 | `9.8:M_plus_5` |
| SLOW | `xiWpM6f27O8` | `12.23s` | `157/9/4/1` | `157/14/4/1` | `0/0/0` | `0/5/0/0` | 0 | `9.8:M_plus_5` |
| SLOW | `Xuwvx3DljqA` | `13.63s` | `137/6/4/2` | `137/11/4/2` | `0/0/0` | `0/5/0/0` | 0 | `14.0:M_plus_5` |
| SLOW | `DaGTcalWMFQ` | `16.49s` | `117/8/4/2` | `117/13/4/2` | `0/0/0` | `0/5/0/0` | 0 | `14.2:M_plus_5` |
| ★WR | `NmMx9s-77Qo` | `9.53s` | `152/8/5/1` | `152/13/5/1` | `0/0/0` | `0/5/0/0` | 0 | `9.9:M_plus_5` |

#### `R159` Botwoon Energy Tank Room — `std=1.62s`, `spread=7.80s` (15.71s–23.51s, med `15.82s`)
- **WR `17.54s` (`+1.72s` vs med, rank `25/28`)** · Bank gap vs WR: `pass4 -35f` → `W3 -49f`

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `DaGTcalWMFQ` | `15.71s` | `299/5/4/3` | `399/13/4/3` | `0/0/0` | `100/8/0/0` | 0 | `3.9:drop_Mx1 13.4:tank(+100) drop_Mx1×3(15.2-16.1s)` |
| FAST | `mfv4I90ZWL4` | `15.72s` | `290/15/7/3` | `399/20/7/3` | `0/0/0` | `109/5/0/0` | 0 | `4.2:small_Ex1(+5) 13.6:tank(+104) 15.5:drop_Mx1 16.0:drop_Mx1 16.5:drop_M+1` |
| FAST | `svVsqDeNl_I` | `15.72s` | `279/6/5/5` | `399/12/5/5` | `0/0/0` | `120/6/0/0` | 0 | `4.2:big_Ex1(+20) 13.6:tank(+100) drop_Mx1×3(15.4-16.4s)` |
| SLOW | `jnaGcFwpS-w` | `17.97s` | `193/10/8/2` | `399/14/8/4` | `0/0/0` | `206/4/0/2` | 0 | `4.2:drop_PBx1 15.4:tank(+206) 17.7:drop_Mx1 18.3:drop_PBx1 18.7:drop_Mx1` |
| SLOW | `mJcJ21tzpm0` | `19.57s` | `299/0/3/5` | `399/16/3/5` | `0/0/0` | `100/16/0/0` | 0 | `3.3:drop_Mx1 12.7:tank(+100) drop_Mx1×3(14.7-15.5s) 20.2:drop_Mx4` |
| SLOW | `wAcNBWtRDv0` | `23.51s` | `126/1/3/2` | `399/15/3/4` | `0/0/0` | `273/14/0/2` | 0 | `4.2:drop_PBx1 15.4:tank(+273) 17.2:drop_PBx1 17.7:drop_Mx1 18.1:drop_Mx1 23.1:drop_Mx5` |
| ★WR | `NmMx9s-77Qo` | `17.54s` | `195/19/5/3` | `399/20/5/5` | `0/0/0` | `204/1/0/2` | 0 | `4.0:drop_PBx1 15.2:tank(+204) 17.1:drop_M+1 18.0:drop_PBx1` |

#### `R126` Wasteland — `std=1.53s`, `spread=7.58s` (11.95s–19.53s, med `12.23s`)
- **WR `12.18s` (`-0.05s` vs med, rank `10/28`)** · Bank gap vs WR: `pass4 +173f` → `W3 +146f`
- **Mechanism:** *Movement Execution / Enemy Hit (Wasteland Return)* — All 14 runs spend 1 PB at ~5.8s and normally take `-40` + `-7` (47 dmg) in 11.95–12.3s (WR 12.18s). Slow runs either take an extra `-40` Dessgeega hit (`dbDYK6db_uo`, 13.54s, 87 dmg) or miss the climb/shinespark/door jump (`kAtr9cPRWQ4`, 15.54s).
- **Non-WR / Alternate Strat:** Largely execution-driven once entry HP >= 150 (`BrtygvDbT_A` 11.95s).

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `BrtygvDbT_A` | `11.95s` | `243/6/4/5` | `196/6/4/4` | `0/0/1` | `0/0/0/0` | 47 | `5.9:sp_PB 9.5:dmg(-40) 13.1:dmg(-7)` |
| FAST | `Q_JtbN15BuI` | `11.98s` | `256/6/1/5` | `209/6/1/4` | `0/0/1` | `0/0/0/0` | 47 | `5.8:sp_PB 9.7:dmg(-40) 13.3:dmg(-7)` |
| FAST | `Xuwvx3DljqA` | `12.03s` | `237/10/2/5` | `190/10/2/4` | `0/0/1` | `0/0/0/0` | 47 | `5.9:sp_PB 9.6:dmg(-40) 13.3:dmg(-7)` |
| SLOW | `0sm2rKllXGg` | `13.98s` | `155/6/5/5` | `108/6/5/4` | `0/0/1` | `0/0/0/0` | 47 | `5.7:sp_PB 9.6:dmg(-40) 13.2:dmg(-7)` |
| SLOW | `kAtr9cPRWQ4` | `15.54s` | `166/6/6/5` | `119/6/6/4` | `0/0/1` | `0/0/0/0` | 47 | `5.8:sp_PB 11.6:dmg(-40) 15.2:dmg(-7)` |
| SLOW | `svVsqDeNl_I` | `19.53s` | `247/2/4/4` | `160/2/4/3` | `0/0/1` | `0/0/0/0` | 87 | `5.7:sp_PB 11.5:dmg(-40) 14.2:dmg(-40) 20.4:dmg(-7)` |
| ★WR | `NmMx9s-77Qo` | `12.18s` | `211/6/3/4` | `164/6/3/3` | `0/0/1` | `0/0/0/0` | 47 | `5.7:sp_PB 9.6:dmg(-40) 13.2:dmg(-7)` |

#### `R095` Bubble Mountain — `std=1.46s`, `spread=7.79s` (4.39s–12.18s, med `7.05s`)
- **WR `6.99s` (`-0.06s` vs med, rank `10/28`)** · Bank gap vs WR: `pass4 +28f` → `W3 +28f`
- **Mechanism:** *Entry-Stock-Gated Branch (Bubble Mountain Super Farm Skip!)* — One of the biggest strategic discoveries in the corpus! Median is 7.22s (WR 6.99s enters `S=2`, spends 2M, exits `S=2`), and low-Super/missed-climb runs drag up to 9.33–12.18s.
- **Non-WR / Alternate Strat:** **MAJOR NON-WR STRAT**: `-ip4LDwDpeo` (**4.39s**, enters `289/7/7/4`) and `k_YR4THHWxE` (**4.53s**, enters `289/14/6/4`) enter with **`S>=6`**, completely **skip all enemy farming**, take -2 chip, spend 1 Super at 5.8s, and exit **2.60s (`-156f`) FASTER than 40:22 WR**!

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `-ip4LDwDpeo` | `4.39s` | `289/7/7/4` | `287/7/6/4` | `0/1/0` | `0/0/0/0` | 2 | `5.1:dmg(-2) 5.8:sp_S` |
| FAST | `k_YR4THHWxE` | `4.53s` | `289/14/6/4` | `287/14/5/4` | `0/1/0` | `0/0/0/0` | 2 | `5.1:dmg(-2) 5.9:sp_S` |
| FAST | `Q_JtbN15BuI` | `6.06s` | `282/7/7/3` | `287/6/7/3` | `1/1/0` | `5/0/1/0` | 0 | `5.4:sp_M 5.8:small_Ex1(+5) 6.0:drop_Sx1 7.1:sp_S` |
| SLOW | `xiWpM6f27O8` | `9.25s` | `289/6/6/4` | `299/6/6/4` | `2/1/0` | `10/2/1/0` | 0 | `4.0:small_Ex2(+10) 8.1:sp_M 8.3:sp_M 8.6:drop_Sx1 9.0:drop_Mx1 9.9:sp_S` |
| SLOW | `dbDYK6db_uo` | `9.33s` | `294/3/4/2` | `294/3/3/2` | `0/1/0` | `0/0/0/0` | 0 | `10.6:sp_S` |
| SLOW | `BrtygvDbT_A` | `12.18s` | `289/8/4/4` | `287/8/4/4` | `0/1/0` | `0/0/1/0` | 2 | `5.6:dmg(-2) 12.0:drop_Sx1 13.3:sp_S` |
| ★WR | `NmMx9s-77Qo` | `6.99s` | `294/12/2/3` | `299/12/2/3` | `2/0/0` | `5/2/0/0` | 0 | `3.2:sp_M 3.9:small_Ex1(+5) 6.3:sp_M 8.1:drop_Mx1` |

#### `R027` Bomb Torizo Room — `std=1.46s`, `spread=5.24s` (31.53s–36.77s, med `31.71s`)
- **WR `31.71s` (`+0.00s` vs med, rank `14/28`)** · Bank gap vs WR: `pass4 +76f` → `W3 +27f`
- **Mechanism:** *Boss Pattern RNG + Missile Drop RNG* — Fast runs (~31.55–31.71s, including WR) get clean quick-kill cycles spending 7 Missiles (receiving +10–12M from orb/Torizo drops). Slow runs (32.85–35.66s) suffer a delayed Bomb Torizo attack/jump pattern or late missile drop, adding +1.1–4.0s.
- **Non-WR / Alternate Strat:** Fastest VODs (`kAtr9cPRWQ4` 31.55s, `mfv4I90ZWL4` 31.58s) exit with M3–4 instead of waiting for M5 when Torizo dies slightly earlier — worth ~0.15s if R30–34 tolerates it.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `mJcJ21tzpm0` | `31.53s` | `99/0/0/0` | `99/5/0/0` | `7/0/0` | `0/12/0/0` | 0 | `25.0:drop_Mx2 sp_M×4(25.2-26.1s) 26.4:drop_Mx2 sp_M×3(26.9-27.5s) 34.0:drop_Mx1 34.1:dr…` |
| FAST | `kAtr9cPRWQ4` | `31.55s` | `99/0/0/0` | `99/4/0/0` | `7/0/0` | `0/11/0/0` | 0 | `25.0:drop_Mx2 sp_M×4(25.3-26.2s) 26.5:M_plus_5 sp_M×3(27.0-27.5s) 34.1:drop_Mx1` |
| FAST | `Q_JtbN15BuI` | `31.56s` | `99/0/0/0` | `99/5/0/0` | `7/0/0` | `0/12/0/0` | 0 | `24.9:M_plus_5 sp_M×4(25.2-26.0s) 26.4:drop_Mx2 sp_M×3(26.9-27.5s) 34.0:drop_Mx1 34.1:dr…` |
| SLOW | `2YkZrf-i4zU` | `35.66s` | `99/0/0/0` | `99/5/0/0` | `6/0/0` | `0/11/0/0` | 0 | `25.0:M_plus_5 sp_M×5(25.4-28.7s) 31.5:M_plus_5 31.7:sp_M 38.1:drop_M+1` |
| SLOW | `bf0S13p1cBA` | `36.34s` | `99/0/0/0` | `99/5/0/0` | `5/0/0` | `10/10/0/0` | 10 | `25.0:drop_Mx1 25.3:sp_M 25.6:sp_M 26.1:drop_Mx1 26.4:sp_M 26.7:dmg(-10) 26.8:sp_M 32.1:…` |
| SLOW | `wAcNBWtRDv0` | `36.77s` | `99/0/0/0` | `99/5/0/0` | `7/0/0` | `0/12/0/0` | 0 | `25.1:drop_Mx2 sp_M×4(25.3-26.2s) 31.6:M_plus_5 sp_M×3(31.9-32.8s) 33.5:drop_M+3` |
| ★WR | `NmMx9s-77Qo` | `31.71s` | `99/0/0/0` | `99/5/0/0` | `7/0/0` | `0/12/0/0` | 0 | `25.1:M_plus_5 sp_M×4(25.3-26.3s) 26.6:drop_Mx2 sp_M×3(27.1-27.7s) 34.2:drop_Mx1 34.4:dr…` |

#### `R060` Pancakes and Wavers Room — `std=1.31s`, `spread=5.54s` (2.33s–7.87s, med `2.81s`)
- **WR `2.35s` (`-0.46s` vs med, rank `3/28`)** · Bank gap vs WR: `pass4 +13f` → `W3 +10f`
- **Mechanism:** *Entry-Stock-Gated Emergency Farm + Waver Drop RNG* — When entering healthy (`E>=175`), Zeni crosses in 2.33–2.35s (WR 2.35s, taking -10 dmg, free +3M drop). Medium entries (`E=152–157`) spend 4 Missiles on Wavers/Choots (3.3–4.2s). Entering injured (`mfv4I90ZWL4`, `E=91` from Attic disaster) cannot survive Bowling Alley's 120 spike dmg, forcing a **PB emergency farm** (`+65E`, 7.87s, **+5.07s**).
- **Non-WR / Alternate Strat:** WR's 2.35s (+3M drop) is a minor luck roll (`-0.45s` vs median 2.80s); the key requirement is entering R060 at `E>=165` so no farm is ever needed.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `9tjlsUxt__E` | `2.33s` | `189/2/8/3` | `179/3/9/3` | `0/0/0` | `0/1/1/0` | 10 | `2.6:dmg(-10) 3.1:drop_M+1 3.7:drop_Sx1` |
| FAST | `kAtr9cPRWQ4` | `2.33s` | `199/0/7/2` | `194/0/7/2` | `0/0/0` | `5/0/0/0` | 10 | `2.7:dmg(-10) 3.2:small_Ex1(+5)` |
| FAST | `dbDYK6db_uo` | `2.35s` | `194/1/8/1` | `199/0/8/1` | `1/0/0` | `15/0/0/0` | 10 | `2.7:dmg(-10) 3.2:small_Ex3(+15) 3.2:sp_M` |
| SLOW | `2YkZrf-i4zU` | `4.16s` | `152/4/7/3` | `162/0/7/3` | `4/0/0` | `20/0/0/0` | 10 | `2.7:dmg(-10) sp_M×4(2.9-4.2s) 5.7:big_Ex1(+20)` |
| SLOW | `QQIYkIDfx-s` | `7.27s` | `107/4/5/3` | `127/4/6/3` | `5/0/0` | `20/5/1/0` | 0 | `2.5:sp_M 3.2:sp_M 3.4:drop_M+3 3.9:sp_M 4.5:drop_Sx1 6.0:sp_M 6.8:sp_M 7.4:big_Ex1(+20)…` |
| SLOW | `mfv4I90ZWL4` | `7.87s` | `91/0/6/1` | `156/2/7/0` | `0/0/1` | `65/2/1/0` | 0 | `2.4:sp_PB 6.0:small_Ex1(+5) 6.0:drop_Mx1 6.3:big_Ex1(+20) 6.9:drop_Sx1 7.9:big_Ex1(+20)…` |
| ★WR | `NmMx9s-77Qo` | `2.35s` | `182/4/4/2` | `172/7/4/2` | `0/0/0` | `0/3/0/0` | 10 | `2.6:dmg(-10) 3.2:drop_M+1 3.8:drop_Mx1` |

#### `R057` Wrecked Ship Main Shaft — `std=1.22s`, `spread=6.25s` (12.70s–18.95s, med `13.13s`)
- **WR `13.38s` (`+0.25s` vs med, rank `20/28`)** · Bank gap vs WR: `pass4 +59f` → `W3 +27f`

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `dbDYK6db_uo` | `12.70s` | `169/9/9/2` | `169/9/9/2` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `kAtr9cPRWQ4` | `12.80s` | `169/5/8/3` | `169/5/8/3` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `Xuwvx3DljqA` | `12.81s` | `167/15/9/4` | `127/15/9/4` | `0/0/0` | `0/0/0/0` | 40 | `9.6:dmg(-40)` |
| SLOW | `xiWpM6f27O8` | `14.41s` | `169/8/6/4` | `129/8/6/4` | `0/0/0` | `0/0/0/0` | 40 | `10.0:dmg(-40)` |
| SLOW | `9tjlsUxt__E` | `15.66s` | `169/2/10/4` | `169/2/10/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `LtkdQ0GGi-M` | `18.95s` | `142/8/8/4` | `62/10/6/5` | `0/2/0` | `0/2/0/1` | 80 | `13.1:dmg(-40) 14.1:sp_S 14.6:drop_PBx1 14.7:dmg(-40) 15.4:sp_S 15.9:drop_Mx1` |
| ★WR | `NmMx9s-77Qo` | `13.38s` | `162/12/6/3` | `162/12/6/3` | `0/0/0` | `0/0/0/0` | 0 | `—` |

#### `R130` Three Musketeers' Room — `std=1.13s`, `spread=3.43s` (9.30s–12.73s, med `10.21s`)
- **WR `11.58s` (`+1.37s` vs med, rank `23/28`)** · Bank gap vs WR: `pass4 +275f` → `W3 +275f`
- **Mechanism:** *Kihunter Pattern RNG / Hit Count (Three Musketeers)* — Clean runs take ONE `-50` hit + `-6` acid (`56 dmg`) in **9.30–9.50s**. **40:22 WR (`11.58s`, Rank 12/14) took TWO `-50` hits (`106 dmg`), losing `+2.08s` vs median and `+2.28s` vs min!** Slowest runs (`12.13–12.41s`) missed a jump/wall-kick.
- **Non-WR / Alternate Strat:** **HIDDEN GOLD BELOW WR**: 11/14 Zeni runs beat WR here; `GigbkkRLxFM`/`oae_m30-cfI` hit **9.30s** (`-2.28s` / `-137f` faster than WR!).

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `GigbkkRLxFM` | `9.30s` | `142/4/5/4` | `86/4/5/4` | `0/0/0` | `0/0/0/0` | 56 | `3.0:dmg(-5) 6.8:dmg(-1) 8.4:dmg(-50)` |
| FAST | `oae_m30-cfI` | `9.30s` | `154/8/3/4` | `98/8/3/4` | `0/0/0` | `0/0/0/0` | 56 | `3.1:dmg(-6) 8.4:dmg(-50)` |
| FAST | `0sm2rKllXGg` | `9.32s` | `108/6/5/4` | `52/6/5/4` | `0/0/0` | `0/0/0/0` | 56 | `3.1:dmg(-6) 8.4:dmg(-50)` |
| SLOW | `BrtygvDbT_A` | `12.41s` | `86/6/4/4` | `31/6/4/4` | `0/0/0` | `0/0/0/0` | 55 | `3.1:dmg(-5) 10.4:dmg(-50)` |
| SLOW | `LtkdQ0GGi-M` | `12.51s` | `126/14/3/4` | `20/14/3/4` | `0/0/0` | `0/0/0/0` | 106 | `3.0:dmg(-5) 6.8:dmg(-1) 8.3:dmg(-50) 12.5:dmg(-50)` |
| SLOW | `mJcJ21tzpm0` | `12.73s` | `145/4/2/4` | `89/4/2/4` | `0/0/0` | `0/0/0/0` | 56 | `3.1:dmg(-6) 8.4:dmg(-50)` |
| ★WR | `NmMx9s-77Qo` | `11.58s` | `164/6/3/3` | `58/6/3/3` | `0/0/0` | `0/0/0/0` | 106 | `3.2:dmg(-4) 3.3:dmg(-1) 7.1:dmg(-1) 8.7:dmg(-50) 10.3:dmg(-50)` |

#### `R194` Rinka Shaft — `std=1.06s`, `spread=3.92s` (16.41s–20.33s, med `16.77s`)
- **WR `17.02s` (`+0.25s` vs med, rank `19/28`)** · Bank gap vs WR: `pass4 +39f` → `W3 +39f`
- **Mechanism:** *Rinka RNG + Pre-MB Setup (Rinka Shaft / Zebetite Approach)* — Note: ledger ticker `R194` averages 16.96s (16.52–19.92s, spending 1 Super at 3.3s; WR 17.02s), reflecting the practice-ROM split boundary around Tourian Eye/Rinka/Recharge. Slow runs (18.5–19.9s) pause or clip Rinkas.
- **Non-WR / Alternate Strat:** Low-variance execution room (`IQR = 0.6s`) once Rinka dodges are clean.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `_hNRTBqbweQ` | `16.41s` | `369/20/8/5` | `369/20/7/5` | `0/1/0` | `0/0/0/0` | 0 | `3.2:sp_S` |
| FAST | `Q_JtbN15BuI` | `16.42s` | `369/20/8/5` | `369/20/7/5` | `0/1/0` | `0/0/0/0` | 0 | `3.2:sp_S` |
| FAST | `DaGTcalWMFQ` | `16.44s` | `369/20/8/5` | `369/20/7/5` | `0/1/0` | `0/0/0/0` | 0 | `3.2:sp_S` |
| SLOW | `0sm2rKllXGg` | `18.85s` | `369/20/8/5` | `369/20/7/5` | `0/1/0` | `0/0/0/0` | 0 | `3.2:sp_S` |
| SLOW | `mfv4I90ZWL4` | `19.92s` | `369/20/8/5` | `369/20/7/5` | `0/1/0` | `0/0/0/0` | 0 | `3.9:sp_S` |
| SLOW | `bf0S13p1cBA` | `20.33s` | `369/20/8/5` | `369/20/7/5` | `0/1/0` | `0/0/0/0` | 0 | `3.2:sp_S` |
| ★WR | `NmMx9s-77Qo` | `17.02s` | `369/20/7/5` | `369/20/6/5` | `0/1/0` | `0/0/0/0` | 0 | `3.2:sp_S` |

#### `R121` Lower Norfair Farming Room — `std=1.06s`, `spread=3.73s` (7.35s–11.08s, med `8.20s`)
- **WR `8.20s` (`+0.00s` vs med, rank `14/28`)** · Bank gap vs WR: `pass4 +73f` → `W3 -12f`
- **Mechanism:** *Drop RNG + Lava/Zebbo Execution (Pre-Ridley Farm)* — Every run farms PBs to 4–5 and energy before Ridley (`14/14` grab `+3–4 PB`, `+23–74E`). Fast runs (`7.44–7.55s`, 0 dmg) hit immediate Viola PBs + bigE drops. Slow runs (10.05–11.08s) take 22–24 lava/enemy damage or wait extra Zebbo cycles for energy/PBs.
- **Non-WR / Alternate Strat:** Our bot can scout Zebbo/Viola drop timing to consistently hit Zeni's `7.44s` gold with `PB=5, S=10, E>=220` — directly unlocking the 60–62s Ridley kill!

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `kt4jb4tWI8o` | `7.35s` | `220/20/10/2` | `243/20/10/5` | `0/1/0` | `23/0/1/3` | 0 | `2.9:drop_PBx1 4.3:E_partial(+18) 4.9:drop_PBx1 5.2:drop_PBx1 6.7:small_Ex1(+5) 7.6:sp_S…` |
| FAST | `GigbkkRLxFM` | `7.44s` | `240/20/10/1` | `280/20/9/5` | `0/1/0` | `40/0/0/4` | 0 | `2.9:drop_PBx1 4.3:big_Ex1(+20) drop_PBx1×3(4.9-6.7s) 7.6:sp_S 8.7:big_Ex1(+20)` |
| FAST | `wAcNBWtRDv0` | `7.47s` | `211/20/10/1` | `249/20/9/5` | `0/1/0` | `38/0/0/4` | 0 | `2.9:drop_PBx1 4.3:E_partial(+18) drop_PBx1×3(4.9-6.5s) 7.6:sp_S 8.7:big_Ex1(+20)` |
| SLOW | `mJcJ21tzpm0` | `10.27s` | `145/20/10/1` | `226/20/9/5` | `0/1/0` | `86/0/0/4` | 5 | `3.0:drop_PBx1 4.3:E_partial(+19) 5.0:drop_PBx1 5.3:drop_PBx1 6.2:dmg(-5) 7.2:E_partial(…` |
| SLOW | `mfv4I90ZWL4` | `10.90s` | `181/20/10/1` | `255/20/9/5` | `0/1/0` | `74/0/0/4` | 0 | `3.0:drop_PBx1 4.3:E_partial(+19) 5.0:drop_PBx1 5.3:drop_PBx1 7.9:big_Ex1(+20) 8.4:small…` |
| SLOW | `-ip4LDwDpeo` | `11.08s` | `189/18/10/1` | `223/18/9/5` | `0/1/0` | `58/0/0/4` | 24 | `3.0:drop_PBx1 4.4:E_partial(+18) 5.3:drop_PBx1 5.4:drop_PBx1 6.2:dmg(-5) 7.7:dmg(-19) 7…` |
| ★WR | `NmMx9s-77Qo` | `8.20s` | `175/20/10/1` | `211/20/10/4` | `0/1/0` | `39/0/1/3` | 3 | `2.9:drop_PBx1 4.4:E_partial(+19) 5.6:drop_PBx1 5.7:dmg(-3) 6.4:drop_PBx1 7.5:sp_S 8.6:d…` |

#### `R069` Hellway — `std=1.04s`, `spread=5.52s` (2.90s–8.42s, med `2.95s`)
- **WR `2.95s` (`+0.00s` vs med, rank `11/28`)** · Bank gap vs WR: `pass4 -14f` → `W3 -14f`
- **Mechanism:** *Execution Error / Low-E Recovery* — 13/14 runs are laser-deterministic at 2.91–2.98s (two `-4` dmg boosts = 8 dmg). The lone 8.42s outlier (`-0Z5D8DJmOg`) entered at `E=35`, messed up the boost, took 12 dmg, and grabbed a +20E drop (+5.47s).
- **Non-WR / Alternate Strat:** Pure deterministic room once entry momentum & `E>=40` are preserved.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `0sm2rKllXGg` | `2.90s` | `65/5/9/2` | `57/5/9/2` | `0/0/0` | `0/0/0/0` | 8 | `2.7:dmg(-4) 3.9:dmg(-4)` |
| FAST | `mJcJ21tzpm0` | `2.90s` | `45/5/9/2` | `37/5/9/2` | `0/0/0` | `0/0/0/0` | 8 | `2.7:dmg(-4) 3.9:dmg(-4)` |
| FAST | `9tjlsUxt__E` | `2.91s` | `62/3/9/3` | `54/3/9/3` | `0/0/0` | `0/0/0/0` | 8 | `2.6:dmg(-4) 3.9:dmg(-4)` |
| SLOW | `_hNRTBqbweQ` | `3.44s` | `117/1/6/0` | `109/1/6/0` | `0/0/0` | `0/0/0/0` | 8 | `2.7:dmg(-4) 3.9:dmg(-4)` |
| SLOW | `bf0S13p1cBA` | `3.84s` | `80/8/8/2` | `68/8/8/2` | `0/0/0` | `0/0/0/0` | 12 | `dmg(-4)×3(2.6-4.9s)` |
| SLOW | `-0Z5D8DJmOg` | `8.42s` | `35/7/10/3` | `43/7/10/3` | `0/0/0` | `20/0/0/0` | 12 | `2.7:dmg(-4) 4.8:dmg(-4) 5.9:dmg(-1) 6.5:dmg(-1) 7.0:big_Ex1(+20) 7.2:dmg(-1) 7.9:dmg(-1)` |
| ★WR | `NmMx9s-77Qo` | `2.95s` | `50/6/6/3` | `42/6/6/3` | `0/0/0` | `0/0/0/0` | 8 | `2.7:dmg(-4) 4.0:dmg(-4)` |

#### `R153` Fish Tank — `std=1.04s`, `spread=5.21s` (2.23s–7.44s, med `2.30s`)
- **WR `2.43s` (`+0.13s` vs med, rank `22/28`)** · Bank gap vs WR: `pass4 +62f` → `W3 +62f`
- **Mechanism:** *Execution Error (Fish Tank Shinespark / Speed Carry)* — 11/14 runs nail the fast 2.23–2.45s crossing (WR 2.43s). Slow runs (`0sm2rKllXGg` 3.48s, `9tjlsUxt__E` 3.56s, `oae_m30-cfI` 7.44s) lost shinespark/speed carry into the room (+1.2–5.1s).
- **Non-WR / Alternate Strat:** Pure deterministic shinespark/carry execution (`2.23s` gold).

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `2YkZrf-i4zU` | `2.23s` | `269/2/9/5` | `269/2/9/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `svVsqDeNl_I` | `2.23s` | `79/7/9/5` | `79/7/9/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `GigbkkRLxFM` | `2.25s` | `166/5/8/5` | `166/5/8/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `9tjlsUxt__E` | `3.56s` | `158/17/9/5` | `158/17/9/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `QQIYkIDfx-s` | `3.93s` | `134/12/9/5` | `134/12/9/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `oae_m30-cfI` | `7.44s` | `171/6/9/5` | `171/6/9/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| ★WR | `NmMx9s-77Qo` | `2.43s` | `134/6/9/5` | `134/6/9/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |

#### `R187` Metroid Room 3 — `std=1.03s`, `spread=4.01s` (6.54s–10.55s, med `7.91s`)
- **WR `8.07s` (`+0.16s` vs med, rank `19/28`)** · Bank gap vs WR: `pass4 -91f` → `W3 -78f`
- **Mechanism:** *Entry-Stock-Gated Super vs Missile Clear + Metroid RNG (Metroid 3)* — Entering with **`S=10`** (`GigbkkRLxFM` **6.56s**, `sp=0/2/0`, 0 dmg) melts Metroids with 2 Supers (`-1.51s` vs WR 8.07s). Entering with `S=1–4` (`9tjlsUxt__E` 9.57s, `ImFCWj415j4` 10.55s) forces 8–11 Missile shots (+3–4s!).
- **Non-WR / Alternate Strat:** **NON-WR STRAT**: `GigbkkRLxFM` (**6.56s**) beats WR (`8.07s`, `4M+1S`) by **1.51s** using `0M + 2S`.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `svVsqDeNl_I` | `6.54s` | `200/20/10/5` | `385/20/10/5` | `0/2/0` | `185/0/2/0` | 0 | `3.5:sp_S 4.5:sp_S 5.0:drop_Sx1 6.6:drop_Sx1 8.0:tank(+185)` |
| FAST | `GigbkkRLxFM` | `6.56s` | `216/20/10/5` | `399/20/9/5` | `0/2/0` | `183/0/1/0` | 0 | `0.6:small_Ex13(+65) 3.4:sp_S 3.8:drop_Sx1 3.8:small_Ex5(+25) 4.5:sp_S 6.3:small_Ex9(+45…` |
| FAST | `_hNRTBqbweQ` | `6.61s` | `313/19/8/5` | `383/20/10/5` | `5/2/0` | `70/6/4/0` | 0 | `sp_M×5(3.2-3.9s) 4.0:drop_Sx2 4.6:sp_S 5.1:drop_Mx2 5.1:drop_Sx1 6.6:sp_S 6.6:drop_Mx1 …` |
| SLOW | `9tjlsUxt__E` | `9.57s` | `199/20/4/5` | `238/20/6/5` | `11/0/0` | `40/11/2/0` | 1 | `sp_M×4(3.8-4.3s) 4.6:drop_Mx2 4.6:drop_Sx1 4.6:small_Ex1(+5) 5.7:dmg(-1) sp_M×4(7.5-8.0…` |
| SLOW | `0sm2rKllXGg` | `10.43s` | `164/20/10/5` | `292/20/10/5` | `0/2/0` | `195/0/2/0` | 67 | `3.5:sp_S 3.8:drop_Sx1 3.9:small_Ex10(+50) 4.6:sp_S 5.1:dmg(-2) 5.2:dmg(-1) 5.4:dmg(-2) …` |
| SLOW | `ImFCWj415j4` | `10.55s` | `233/20/1/5` | `284/18/8/5` | `8/0/0` | `120/6/7/0` | 69 | `sp_M×4(3.8-4.3s) 4.5:big_Ex2(+40) 4.6:drop_M+3 4.6:drop_Sx1 5.8:dmg(-2) 5.9:dmg(-1) 6.1…` |
| ★WR | `NmMx9s-77Qo` | `8.07s` | `124/20/6/5` | `363/20/7/5` | `4/1/0` | `239/4/2/0` | 0 | `0.6:tank(+120) sp_M×4(3.2-3.7s) 3.9:drop_M+3 6.5:E_partial(+59) 6.8:big_Ex1(+20) 6.8:dr…` |

#### `R179` Parlor and Alcatraz — `std=1.03s`, `spread=3.96s` (3.18s–7.14s, med `3.23s`)
- **WR `3.18s` (`-0.05s` vs med, rank `1/28`)** · Bank gap vs WR: `pass4 -2f` → `W3 +197f`
- **Mechanism:** *Movement Execution / Ship-Skip Setup (Parlor Return)* — Bimodal human execution: 10/14 runs nail the fast 3.18–3.30s crossing (WR `3.18s`, Rank 1/14!), while 4 runs (`5.16–5.34s`, +2.0s) miss the fast descent/turn.
- **Non-WR / Alternate Strat:** Pure deterministic movement target (`3.18s`).

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST ★WR | `NmMx9s-77Qo` | `3.18s` | `81/10/4/3` | `81/10/4/3` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `kt4jb4tWI8o` | `3.19s` | `86/6/6/2` | `86/6/6/2` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `xiWpM6f27O8` | `3.19s` | `78/10/2/5` | `78/10/2/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `ImFCWj415j4` | `5.19s` | `94/4/1/3` | `94/4/1/3` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `mfv4I90ZWL4` | `5.34s` | `49/8/7/2` | `49/8/7/2` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `svVsqDeNl_I` | `7.14s` | `133/6/1/3` | `63/8/1/3` | `0/0/0` | `0/2/0/0` | 70 | `3.8:dmg(-1) 4.2:drop_Mx1 5.9:dmg(-69)` |

#### `R058` Attic — `std=1.00s`, `spread=4.79s` (9.09s–13.88s, med `9.38s`)
- **WR `9.67s` (`+0.29s` vs med, rank `16/28`)** · Bank gap vs WR: `pass4 +240f` → `W3 +102f`
- **Mechanism:** *Enemy RNG / Movement Execution + PB-Opener* — All 14 Zeni runs spend 1 PB at 2.2–2.3s on entry, then clear robots with 5–8M + 2S. Clean runs hit 9.09–9.86s (0 dmg, collecting +20E in 10/14 runs). Taking a -16 Kihunter/Atomic hit pushes to 10.8–11.3s; catastrophic 80 dmg (`mfv4I90ZWL4`, 13.88s, exit E86) triggers a +7.3s emergency farm cascade in R060 and R070!
- **Non-WR / Alternate Strat:** `2YkZrf-i4zU` (9.09s, fastest) spends only `2M + 3S + 1PB` (more Supers, fewer Missiles) and recovers `+2M +1S` on exit, beating WR (9.67s, `8M + 2S + 1PB`) by 0.58s!

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `2YkZrf-i4zU` | `9.09s` | `147/4/9/4` | `147/4/7/3` | `2/3/1` | `0/2/1/0` | 0 | `2.3:sp_PB 3.0:sp_M sp_S×3(5.4-8.9s) 9.3:sp_M 10.2:drop_Mx1 10.3:drop_Sx1` |
| FAST | `QQIYkIDfx-s` | `9.10s` | `107/4/7/4` | `107/4/4/3` | `2/3/1` | `0/2/0/0` | 0 | `2.2:sp_PB 3.0:sp_M sp_S×3(5.4-8.9s) 9.3:sp_M 10.1:drop_Mx1` |
| FAST | `mJcJ21tzpm0` | `9.13s` | `147/4/10/2` | `147/4/8/1` | `2/3/1` | `0/2/1/0` | 0 | `2.3:sp_PB 3.1:sp_M sp_S×3(5.5-9.0s) 9.4:sp_M 10.2:drop_Mx1 10.3:drop_Sx1` |
| SLOW | `BrtygvDbT_A` | `10.83s` | `147/6/9/4` | `151/4/5/3` | `4/4/1` | `20/2/0/0` | 16 | `2.2:sp_PB sp_M×4(3.0-6.6s) 7.3:sp_S 9.1:sp_S 9.5:dmg(-16) 9.5:sp_S 10.4:sp_S 11.0:drop_…` |
| SLOW | `oae_m30-cfI` | `11.31s` | `127/10/9/4` | `151/2/7/3` | `8/2/1` | `40/0/0/0` | 16 | `2.2:sp_PB sp_M×4(3.0-6.5s) 7.2:sp_S 9.1:sp_S 9.5:dmg(-16) sp_M×4(9.5-10.8s) 11.7:big_Ex…` |
| SLOW | `mfv4I90ZWL4` | `13.88s` | `161/6/9/2` | `86/0/6/1` | `7/3/1` | `5/1/0/0` | 80 | `2.2:sp_PB 3.0:sp_M 4.1:sp_M 5.8:dmg(-20) sp_M×3(6.9-7.7s) 8.4:sp_S 10.3:sp_S 11.4:drop_…` |
| ★WR | `NmMx9s-77Qo` | `9.67s` | `162/12/6/3` | `162/4/4/2` | `8/2/1` | `0/0/0/0` | 0 | `2.2:sp_PB sp_M×4(3.0-6.6s) 7.3:sp_S 9.2:sp_S sp_M×4(9.5-10.6s)` |

#### `R185` Metroid Room 1 — `std=1.00s`, `spread=4.03s` (7.67s–11.70s, med `8.52s`)
- **WR `10.77s` (`+2.25s` vs med, rank `27/28`)** · Bank gap vs WR: `pass4 -244f` → `W3 -227f`
- **Mechanism:** *Metroid Pattern / Grab RNG + Super Usage* — Fast runs (`GigbkkRLxFM` 7.67s, `dbDYK6db_uo` 7.82s, `-ip4LDwDpeo` 7.84s) clear with `1M + 0–1S` and ~31–35 dmg while refilling `+90–105E +11–17M`. **40:22 WR (`10.77s`, Rank 13/14) lost `+2.09s` vs median and `+3.10s` vs min**, burning 3 Supers and taking 50 dmg!
- **Non-WR / Alternate Strat:** **#1 HIDDEN GOLD BELOW WR (`+3.10s`)**: WR's R185 was nearly his worst in the corpus! Clean Metroid 1 freeze-shatter easily beats WR by 2–3s.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `GigbkkRLxFM` | `7.67s` | `159/10/3/5` | `218/20/6/5` | `1/1/0` | `90/11/4/0` | 31 | `2.6:sp_M 3.3:sp_S 3.4:big_Ex2(+40) 3.4:drop_Mx2 3.4:drop_Sx1 4.4:dmg(-1) 4.5:dmg(-1) 5.…` |
| FAST | `mJcJ21tzpm0` | `7.67s` | `139/5/2/4` | `173/20/5/5` | `1/0/0` | `65/16/3/1` | 31 | `2.5:sp_M 3.4:drop_PBx1 4.5:dmg(-2) 4.8:drop_Mx3 5.9:dmg(-29) 7.9:drop_Sx3 9.4:drop_Mx5 …` |
| FAST | `wAcNBWtRDv0` | `7.74s` | `103/8/4/5` | `240/20/6/5` | `1/1/0` | `165/13/3/0` | 28 | `2.6:sp_M 3.4:sp_S 3.5:small_Ex5(+25) 3.5:drop_Mx2 3.5:drop_Sx1 4.5:dmg(-2) 5.9:dmg(-26)…` |
| SLOW | `k_YR4THHWxE` | `10.33s` | `155/4/2/4` | `218/20/3/4` | `1/1/0` | `116/17/2/0` | 53 | `2.6:sp_M 3.4:sp_S 3.5:drop_Mx2 3.5:small_Ex6(+30) 4.5:dmg(-2) 6.0:dmg(-31) 7.7:dmg(-1) …` |
| SLOW ★WR | `NmMx9s-77Qo` | `10.77s` | `86/16/3/3` | `127/20/5/4` | `1/3/0` | `91/5/5/1` | 50 | `2.6:sp_M 3.3:sp_S 3.5:small_Ex1(+5) 3.5:drop_Mx1 3.5:drop_Sx3 4.4:dmg(-1) 4.5:dmg(-1) 6…` |
| SLOW | `oae_m30-cfI` | `11.70s` | `153/1/1/4` | `118/20/6/5` | `1/0/0` | `85/20/5/1` | 120 | `2.4:sp_M 3.8:drop_Mx2 3.8:drop_Sx1 4.1:drop_Mx1 5.1:dmg(-10) 6.5:dmg(-13) 8.4:dmg(-46) …` |

#### `R148` Warehouse Zeela Room — `std=0.97s`, `spread=4.28s` (4.66s–8.94s, med `4.79s`)
- **WR `5.31s` (`+0.52s` vs med, rank `23/28`)** · Bank gap vs WR: `pass4 -4f` → `W3 -4f`

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `k_YR4THHWxE` | `4.66s` | `154/4/10/4` | `179/6/10/4` | `0/0/0` | `25/2/0/0` | 0 | `5.6:small_Ex1(+5) 6.4:big_Ex1(+20) 6.4:drop_Mx1` |
| FAST | `mJcJ21tzpm0` | `4.68s` | `154/3/10/5` | `169/3/10/5` | `0/0/0` | `15/0/0/0` | 0 | `5.6:small_Ex1(+5) 6.4:small_Ex2(+10)` |
| FAST | `dbDYK6db_uo` | `4.68s` | `109/6/10/4` | `129/10/10/4` | `0/0/0` | `20/4/0/0` | 0 | `5.6:big_Ex1(+20) 6.4:drop_Mx2` |
| SLOW | `mfv4I90ZWL4` | `6.42s` | `229/12/9/4` | `229/12/10/4` | `0/0/0` | `0/0/1/0` | 0 | `6.5:drop_Sx1` |
| SLOW | `wAcNBWtRDv0` | `7.57s` | `89/3/10/5` | `89/5/10/4` | `0/0/1` | `0/2/0/0` | 0 | `2.9:sp_PB 8.3:drop_Mx1` |
| SLOW | `svVsqDeNl_I` | `8.94s` | `74/3/10/5` | `79/7/10/5` | `0/0/0` | `5/4/0/0` | 0 | `7.6:small_Ex1(+5) 9.2:drop_Mx1 10.3:drop_Mx1` |
| ★WR | `NmMx9s-77Qo` | `5.31s` | `134/2/10/5` | `134/6/10/5` | `0/0/0` | `0/4/0/0` | 0 | `6.2:drop_Mx1 7.0:drop_Mx1` |

#### `R157` Botwoon Hallway — `std=0.96s`, `spread=4.97s` (5.06s–10.03s, med `5.19s`)
- **WR `5.19s` (`+0.00s` vs med, rank `14/27`)** · Bank gap vs WR: `pass4 +44f` → `W3 +48f`

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `kAtr9cPRWQ4` | `5.06s` | `41/6/8/4` | `41/6/8/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `wAcNBWtRDv0` | `5.06s` | `36/5/8/3` | `36/5/8/3` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `9tjlsUxt__E` | `5.07s` | `99/17/8/4` | `99/17/8/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `2YkZrf-i4zU` | `5.97s` | `210/2/8/4` | `210/2/8/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `mfv4I90ZWL4` | `6.31s` | `170/12/8/3` | `170/12/8/3` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `Q_JtbN15BuI` | `10.03s` | `71/10/8/4` | `71/10/8/3` | `0/0/1` | `0/0/0/0` | 0 | `3.6:sp_PB` |
| ★WR | `NmMx9s-77Qo` | `5.19s` | `75/6/8/4` | `75/6/8/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |

#### `R100` Bat Cave — `std=0.91s`, `spread=3.08s` (3.49s–6.57s, med `5.41s`)
- **WR `6.57s` (`+1.16s` vs med, rank `27/27`)** · Bank gap vs WR: `pass4 +114f` → `W3 +236f`
- **Mechanism:** *Entry-Stock-Gated Farm + Gamet Drop RNG* — Zeni farms Gamets on return from Speed Booster to hit Ridley/Wave ammo targets (`M~15, S~7–8`). **40:22 WR (`6.57s`) is literally his SLOWEST of all 14 VODs (+1.42s vs median, +1.93s vs min)** because WR entered at `S=2` (from his bad Phantoon Super drops!) and had to wait for `+6S +8M`!
- **Non-WR / Alternate Strat:** **MAJOR NON-WR STRAT**: `0sm2rKllXGg` (**4.64s**), `k_YR4THHWxE` (**4.68s**), and `GigbkkRLxFM` (**4.71s**) enter with `S>=5`, needing only `+1–2S` + Missiles — beating WR by **1.86–1.93s (`-112f` to `-116f`)**!

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `Xuwvx3DljqA` | `3.49s` | `299/7/7/3` | `297/15/7/3` | `0/0/0` | `0/8/0/0` | 2 | `4.6:drop_Mx4 5.5:dmg(-2)` |
| FAST | `svVsqDeNl_I` | `4.63s` | `294/3/6/5` | `297/11/8/5` | `0/0/0` | `5/8/2/0` | 2 | `3.3:small_Ex1(+5) 3.3:drop_Mx1 3.3:drop_Sx2 6.5:drop_Mx3 6.7:dmg(-2)` |
| FAST | `0sm2rKllXGg` | `4.64s` | `299/4/5/3` | `297/15/6/3` | `0/0/0` | `0/11/1/0` | 2 | `4.8:drop_Mx4 5.1:drop_M+3 5.1:drop_Sx1 6.7:dmg(-2)` |
| SLOW | `jnaGcFwpS-w` | `6.54s` | `282/2/5/3` | `295/15/9/4` | `1/0/0` | `15/14/4/1` | 2 | `2.2:sp_M 2.9:small_Ex2(+10) 2.9:drop_Mx2 2.9:drop_Sx1 4.7:small_Ex1(+5) 4.7:drop_Sx1 6.…` |
| SLOW | `bf0S13p1cBA` | `6.56s` | `289/4/7/3` | `297/15/10/3` | `0/0/0` | `10/11/3/0` | 2 | `3.4:small_Ex2(+10) 3.4:drop_Sx3 6.5:drop_Mx3 6.9:M_plus_5 8.5:dmg(-2)` |
| SLOW ★WR | `NmMx9s-77Qo` | `6.57s` | `299/8/2/3` | `297/15/8/3` | `1/0/0` | `0/8/6/0` | 2 | `2.3:sp_M 3.0:drop_Sx1 4.4:drop_Mx4 4.8:drop_Sx4 6.4:drop_Sx1 8.2:dmg(-2)` |

#### `R147` Warehouse Kihunter Room — `std=0.89s`, `spread=3.82s` (2.90s–6.72s, med `3.09s`)
- **WR `3.11s` (`+0.02s` vs med, rank `15/28`)** · Bank gap vs WR: `pass4 -36f` → `W3 -36f`
- **Mechanism:** *Execution Error / Kihunter Clip* — 11/14 runs are tightly clustered at 2.93–3.15s (WR 3.11s). Single outlier (`GigbkkRLxFM`, 6.72s, -5 dmg) clipped a Kihunter/missed speed carry.
- **Non-WR / Alternate Strat:** Deterministic 2.95s room.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `BrtygvDbT_A` | `2.90s` | `133/4/10/5` | `133/4/10/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `DaGTcalWMFQ` | `2.91s` | `221/2/9/5` | `221/2/9/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `-ip4LDwDpeo` | `2.93s` | `133/8/9/5` | `133/8/9/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `mJcJ21tzpm0` | `3.64s` | `154/3/7/5` | `154/3/10/5` | `0/1/0` | `0/0/4/0` | 0 | `6.0:sp_S 6.3:drop_Sx1 6.4:drop_Sx3` |
| SLOW | `svVsqDeNl_I` | `6.14s` | `74/3/10/5` | `74/3/10/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `GigbkkRLxFM` | `6.72s` | `171/1/9/5` | `166/1/9/5` | `0/0/0` | `0/0/0/0` | 5 | `6.2:dmg(-5)` |
| ★WR | `NmMx9s-77Qo` | `3.11s` | `134/2/10/5` | `134/2/10/5` | `0/0/0` | `0/0/0/0` | 0 | `—` |

#### `R118` Wasteland — `std=0.81s`, `spread=3.41s` (13.76s–17.17s, med `14.46s`)
- **WR `13.79s` (`-0.68s` vs med, rank `2/28`)** · Bank gap vs WR: `pass4 +86f` → `W3 +87f`
- **Mechanism:** *Risk-Reward Damage Boost / Enemy RNG (Wasteland Down)* — **40:22 WR (`13.79s`) is Rank 1/14 (`-0.64s` vs median 14.43s)**! Look at the event signature: WR took a single **`-50` contact boost** at 13.8s (`57 dmg` total), whereas 12+ other runs took two `-15` hits (`37 dmg`, 14.24–15.42s). Slow outlier (`k_YR4THHWxE`, 17.17s) missed a jump/door timing.
- **Non-WR / Alternate Strat:** WR-luck / high-damage trade (`-20 HP` extra for `-0.64s`); viable if entering R118 with `E>=120` since Metal Pirates (R119) refills +160E right after!

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `xiWpM6f27O8` | `13.76s` | `114/17/6/2` | `57/17/5/1` | `0/1/1` | `0/0/0/0` | 57 | `2.5:dmg(-7) 8.8:sp_PB 13.7:dmg(-50) 15.3:sp_S` |
| FAST ★WR | `NmMx9s-77Qo` | `13.79s` | `124/20/7/2` | `67/20/6/1` | `0/1/1` | `0/0/0/0` | 57 | `2.6:dmg(-7) 8.8:sp_PB 13.8:dmg(-50) 15.4:sp_S` |
| FAST | `_hNRTBqbweQ` | `14.14s` | `77/20/7/2` | `40/20/6/1` | `0/1/1` | `0/0/0/0` | 37 | `2.5:dmg(-7) 8.8:sp_PB 13.3:dmg(-15) 14.9:dmg(-15) 15.7:sp_S` |
| SLOW | `bf0S13p1cBA` | `16.19s` | `125/20/9/2` | `88/20/8/1` | `0/1/1` | `0/0/0/0` | 37 | `2.5:dmg(-7) 8.7:sp_PB 13.3:dmg(-15) 14.8:dmg(-15) 15.7:sp_S` |
| SLOW | `svVsqDeNl_I` | `16.23s` | `125/16/6/2` | `88/16/5/1` | `0/1/1` | `0/0/0/0` | 37 | `2.5:dmg(-7) 8.8:sp_PB 13.4:dmg(-15) 14.9:dmg(-15) 15.8:sp_S` |
| SLOW | `k_YR4THHWxE` | `17.17s` | `134/20/5/2` | `97/20/4/1` | `0/1/1` | `0/0/0/0` | 37 | `2.5:dmg(-7) 8.8:sp_PB 13.5:dmg(-15) 15.8:dmg(-15) 18.7:sp_S` |

#### `R158` Botwoon's Room — `std=0.78s`, `spread=2.63s` (13.03s–15.66s, med `13.71s`)
- **WR `13.18s` (`-0.53s` vs med, rank `2/27`)** · Bank gap vs WR: `pass4 +732f` → `W3 +559f`
- **Mechanism:** *Boss Pattern RNG + Post-Kill Drop Collection (Botwoon)* — All 14 Zeni runs use the **Wave-only SBA (1 PB at 5.0s) + 5 Supers + 3–6 Missiles 1-cycle** (`13.03–15.04s`, med `13.41s`, WR `13.18s`). Fast runs (13.03–13.23s) kill with 3 Missiles and quick loot; slow runs (14.79–15.04s) fire 6 Missiles or wait for extra E/PB drops. Note: WR got `got_PB=0` (exiting `PB=3`), causing his **+1.73s R159 Puyo PB-farm tax**!
- **Non-WR / Alternate Strat:** `BrtygvDbT_A` (`13.03s`, fastest) exits at `294/9/3/5` (`+200E +2PB`!) — proving fast kill AND full PB loot are simultaneously achievable.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `BrtygvDbT_A` | `13.03s` | `94/8/8/4` | `294/9/3/5` | `3/5/1` | `200/4/0/2` | 0 | `5.0:sp_PB sp_S×5(7.7-9.2s) sp_M×3(10.3-10.7s) 12.9:drop_Mx1 12.9:drop_PBx2 13.1:drop_Mx…` |
| FAST ★WR | `NmMx9s-77Qo` | `13.18s` | `75/6/8/4` | `195/19/5/3` | `3/5/1` | `120/16/2/0` | 0 | `5.1:sp_PB sp_S×5(7.8-9.2s) sp_M×3(10.3-10.7s) 13.1:drop_Sx1 13.1:big_Ex2(+40) big_Ex1(+…` |
| FAST | `ImFCWj415j4` | `13.23s` | `101/12/8/4` | `161/13/3/4` | `5/5/1` | `60/6/0/1` | 0 | `4.3:sp_PB sp_S×5(7.0-8.4s) sp_M×5(8.9-10.2s) 12.1:big_Ex2(+40) 12.3:drop_PBx1 13.2:big_…` |
| SLOW | `Q_JtbN15BuI` | `15.16s` | `71/10/8/3` | `231/10/5/3` | `6/4/1` | `160/6/1/1` | 0 | `4.4:sp_PB sp_S×4(7.1-8.3s) sp_M×6(9.8-10.6s) 13.7:big_Ex2(+40) 13.7:drop_Mx1 13.7:drop_…` |
| SLOW | `bf0S13p1cBA` | `15.27s` | `103/8/8/3` | `223/12/4/3` | `6/4/1` | `120/10/0/1` | 0 | `5.1:sp_PB sp_S×4(7.8-8.9s) sp_M×6(10.5-11.4s) 14.4:big_Ex2(+40) 15.4:drop_PBx1 16.9:big…` |
| SLOW | `jnaGcFwpS-w` | `15.66s` | `113/6/8/3` | `193/10/8/2` | `6/4/1` | `80/10/4/0` | 0 | `5.1:sp_PB sp_S×4(7.7-8.9s) sp_M×6(10.3-11.2s) 14.6:drop_Mx2 14.6:drop_Sx1 14.7:drop_Mx1…` |

#### `R186` Metroid Room 2 — `std=0.77s`, `spread=3.30s` (3.29s–6.59s, med `3.45s`)
- **WR `3.43s` (`-0.02s` vs med, rank `12/28`)** · Bank gap vs WR: `pass4 +5f` → `W3 +76f`
- **Mechanism:** *Entry-Stock-Gated Missile vs Screw/Beam Clear (Metroid 2)* — 11/14 runs finish cleanly in **3.29–3.60s** (`0` ammo spent, `2–13 dmg`, WR 3.43s). Slow runs (`mfv4I90ZWL4` 4.91s, `ImFCWj415j4` 5.47s, `BrtygvDbT_A` 6.59s) entered low on Supers/Missiles (`S=1–3`) or got grabbed and had to fire 4–10 Missiles.
- **Non-WR / Alternate Strat:** Deterministic ~3.35s when entering with `S>=5` and clean freeze timing.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `oae_m30-cfI` | `3.29s` | `118/20/6/5` | `115/20/7/5` | `0/0/0` | `0/0/1/0` | 3 | `3.2:dmg(-1) 3.8:dmg(-2) 4.1:drop_Sx1` |
| FAST | `Q_JtbN15BuI` | `3.31s` | `155/20/6/5` | `153/20/5/5` | `0/1/0` | `0/0/0/0` | 2 | `3.2:dmg(-1) 3.3:dmg(-1) 4.1:sp_S` |
| FAST | `Xuwvx3DljqA` | `3.34s` | `227/16/5/5` | `254/20/7/5` | `0/0/0` | `40/4/2/0` | 13 | `3.2:dmg(-1) 3.8:dmg(-2) 4.1:small_Ex6(+30) 4.1:drop_Mx2 4.1:drop_Sx2 4.8:small_Ex2(+10)…` |
| SLOW | `mfv4I90ZWL4` | `4.91s` | `209/19/7/2` | `276/20/8/3` | `0/1/0` | `70/1/2/1` | 3 | `dmg(-1)×3(3.3-3.9s) 4.9:big_Ex2(+40) 4.9:drop_M+1 4.9:drop_PBx1 4.9:sp_S 5.1:big_Ex1(+2…` |
| SLOW | `ImFCWj415j4` | `5.47s` | `210/15/1/5` | `233/20/1/5` | `4/0/0` | `45/9/0/0` | 22 | `4.3:dmg(-1) 4.6:dmg(-1) sp_M×3(5.0-5.3s) 5.5:dmg(-10) 5.7:sp_M 6.0:small_Ex5(+25) 6.6:b…` |
| SLOW | `BrtygvDbT_A` | `6.59s` | `296/11/3/5` | `334/9/5/5` | `10/0/0` | `50/8/2/0` | 12 | `3.3:dmg(-1) 3.4:dmg(-1) sp_M×4(4.2-4.7s) 4.9:small_Ex2(+10) 4.9:drop_M+3 4.9:drop_Sx1 5…` |
| ★WR | `NmMx9s-77Qo` | `3.43s` | `127/20/5/4` | `124/20/6/5` | `0/0/0` | `0/0/1/1` | 3 | `3.3:dmg(-1) 3.9:dmg(-2) 4.3:drop_PBx1 4.3:drop_Sx1` |

#### `R115` The Worst Room In The Game — `std=0.74s`, `spread=3.38s` (10.65s–14.03s, med `10.94s`)
- **WR `11.25s` (`+0.31s` vs med, rank `19/26`)** · Bank gap vs WR: `pass4 +91f` → `W3 +108f`
- **Mechanism:** *Movement / Enemy RNG (Worst Room Climb)* — Fast climbs (`mfv4I90ZWL4`, `k_YR4THHWxE`, `dbDYK6db_uo`) nail 10.78s (1 PB at 4.1s, 0 dmg). WR (`11.25s`, +0.37s vs med) had a slightly slower climb; slow runs (11.9–12.2s) miss a wall-jump or wait on a pirate.
- **Non-WR / Alternate Strat:** WR is 9th/11 here (`+0.47s` above Zeni's 10.78s gold) — clean movement beats WR deterministically.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `svVsqDeNl_I` | `10.65s` | `101/16/6/5` | `101/16/6/4` | `0/0/1` | `0/0/0/0` | 0 | `4.1:sp_PB` |
| FAST | `_hNRTBqbweQ` | `10.77s` | `58/20/6/5` | `58/20/6/4` | `0/0/1` | `0/0/0/0` | 0 | `4.2:sp_PB` |
| FAST | `mfv4I90ZWL4` | `10.78s` | `105/20/7/5` | `105/20/7/4` | `0/0/1` | `0/0/0/0` | 0 | `4.1:sp_PB` |
| SLOW | `-0Z5D8DJmOg` | `12.20s` | `122/20/5/5` | `122/20/5/4` | `0/0/1` | `0/0/0/0` | 0 | `4.0:sp_PB` |
| SLOW | `LtkdQ0GGi-M` | `12.20s` | `104/20/6/5` | `104/20/6/4` | `0/0/1` | `0/0/0/0` | 0 | `4.2:sp_PB` |
| SLOW | `8NafAkVwBo8` | `14.03s` | `115/15/8/5` | `65/15/8/4` | `0/0/1` | `0/0/0/0` | 50 | `4.2:sp_PB 13.6:dmg(-50)` |
| ★WR | `NmMx9s-77Qo` | `11.25s` | `105/20/6/5` | `105/20/6/4` | `0/0/1` | `0/0/0/0` | 0 | `4.3:sp_PB` |

#### `R068` Caterpillar Room — `std=0.73s`, `spread=2.23s` (11.08s–13.31s, med `12.72s`)
- **WR `12.65s` (`-0.07s` vs med, rank `10/28`)** · Bank gap vs WR: `pass4 +16f` → `W3 +16f`
- **Mechanism:** *Entry-Stock-Gated Branch (Cacatac Super Farm Skip)* — Median Zeni (12.88s) enters with `S=4–7` and stops ~1.6s to kill Cacatacs for `+2S` (WR 12.65s enters `S=4` -> exits `S=6`).
- **Non-WR / Alternate Strat:** **MAJOR NON-WR STRAT**: `dbDYK6db_uo` (11.12s, enters `S=8`) and `-0Z5D8DJmOg` (11.21s, enters `S=10`) **completely skip the Cacatac farm**, saving **1.53–1.76s** (`-92f` to `-106f`) over WR/median!

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `mJcJ21tzpm0` | `11.08s` | `45/5/9/2` | `45/5/9/2` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `dbDYK6db_uo` | `11.12s` | `77/0/8/2` | `77/0/8/2` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `Xuwvx3DljqA` | `11.16s` | `55/10/10/3` | `55/10/10/3` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `mfv4I90ZWL4` | `13.15s` | `54/2/6/1` | `54/2/8/1` | `0/0/0` | `0/0/2/0` | 0 | `13.7:drop_Sx1 15.0:drop_Sx1` |
| SLOW | `kt4jb4tWI8o` | `13.19s` | `36/2/6/2` | `36/1/8/2` | `1/0/0` | `0/0/2/0` | 0 | `10.9:sp_M 11.9:drop_Sx1 13.3:drop_Sx1` |
| SLOW | `_hNRTBqbweQ` | `13.31s` | `117/2/4/0` | `117/1/6/0` | `1/0/0` | `0/0/2/0` | 0 | `12.6:sp_M 13.5:drop_Sx1 15.2:drop_Sx1` |
| ★WR | `NmMx9s-77Qo` | `12.65s` | `50/7/4/3` | `50/6/6/3` | `1/0/0` | `0/0/2/0` | 0 | `12.4:sp_M 13.4:drop_Sx1 14.6:drop_Sx1` |

#### `R131` Single Chamber — `std=0.70s`, `spread=2.06s` (11.30s–13.36s, med `11.57s`)
- **WR missing in ledger** · Bank gap vs WR: `pass4 +84f` → `W3 +84f`
- **Mechanism:** *Risk-Reward Damage Boost vs Safe Drop Collection* — Clean bimodal split! Fast runs (`11.30–11.31s`, `dbDYK6db_uo`, `oae_m30-cfI`, `mfv4I90ZWL4`) take a **`-12` Alcoon/Multiviola damage boost** straight down. Slow runs (`12.75–13.36s`) take 0 dmg and stop/detour for a `+5E` or `+2M` drop (`+1.5–2.0s`).
- **Non-WR / Alternate Strat:** Take the `-12` boost line whenever `E>=45` to hit 11.30s.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `dbDYK6db_uo` | `11.30s` | `44/8/5/3` | `32/8/5/3` | `0/0/0` | `0/0/0/0` | 12 | `13.4:dmg(-12)` |
| FAST | `oae_m30-cfI` | `11.31s` | `98/8/3/4` | `86/8/3/4` | `0/0/0` | `0/0/0/0` | 12 | `13.0:dmg(-12)` |
| FAST | `mfv4I90ZWL4` | `11.31s` | `116/10/2/4` | `104/10/2/4` | `0/0/0` | `0/0/0/0` | 12 | `13.5:dmg(-12)` |
| SLOW | `kt4jb4tWI8o` | `12.88s` | `30/12/3/4` | `50/12/3/4` | `0/0/0` | `20/0/0/0` | 0 | `14.9:big_Ex1(+20)` |
| SLOW | `9tjlsUxt__E` | `12.93s` | `98/11/2/4` | `103/11/2/4` | `0/0/0` | `5/0/0/0` | 0 | `15.1:small_Ex1(+5)` |
| SLOW | `BrtygvDbT_A` | `13.36s` | `31/6/4/4` | `31/8/4/4` | `0/0/0` | `0/2/0/0` | 0 | `15.1:drop_Mx1` |

#### `R128` Lower Norfair Fireflea Room — `std=0.68s`, `spread=3.33s` (6.30s–9.63s, med `6.59s`)
- **WR `6.72s` (`+0.13s` vs med, rank `21/28`)** · Bank gap vs WR: `pass4 +91f` → `W3 +138f`
- **Mechanism:** *Movement Execution / Fireflea-Boulder Timing* — 12/14 runs cluster at 6.42–6.80s (WR 6.72s). Outliers (`oae_m30-cfI` 7.87s, `BrtygvDbT_A` 9.63s) clipped a ledge/Fune/boulder.
- **Non-WR / Alternate Strat:** Deterministic movement target (`6.42–6.51s`); Wave 3 already reached `594f` (+22f vs WR).

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `svVsqDeNl_I` | `6.30s` | `110/2/4/3` | `100/2/4/3` | `0/0/0` | `0/0/0/0` | 10 | `6.0:dmg(-10)` |
| FAST | `9tjlsUxt__E` | `6.42s` | `165/11/2/4` | `155/11/2/4` | `0/0/0` | `0/0/0/0` | 10 | `6.0:dmg(-10)` |
| FAST | `mJcJ21tzpm0` | `6.47s` | `145/4/2/4` | `145/4/2/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `DaGTcalWMFQ` | `7.60s` | `199/7/5/3` | `199/7/5/3` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `oae_m30-cfI` | `7.87s` | `154/8/3/4` | `154/8/3/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `BrtygvDbT_A` | `9.63s` | `96/6/4/4` | `86/6/4/4` | `0/0/0` | `0/0/0/0` | 10 | `5.1:dmg(-10)` |
| ★WR | `NmMx9s-77Qo` | `6.72s` | `164/6/3/3` | `164/6/3/3` | `0/0/0` | `0/0/0/0` | 0 | `—` |

#### `R127` Red Kihunter Shaft — `std=0.67s`, `spread=2.23s` (14.96s–17.19s, med `15.88s`)
- **WR `15.61s` (`-0.27s` vs med, rank `10/28`)** · Bank gap vs WR: `pass4 +512f` → `W3 +91f`
- **Mechanism:** *Movement Execution / Kihunter RNG (Red Kihunter Shaft Up)* — Clean climbs take 15.03–15.50s (0 dmg, 0 PB). WR (`15.61s`) is slightly slower than median (`15.50s`). The 17.01s outlier (`BrtygvDbT_A`) took two `-50` Kihunter hits (100 dmg).
- **Non-WR / Alternate Strat:** `mfv4I90ZWL4` (15.03s) and `-ip4LDwDpeo` (15.08s) beat WR by ~0.55s with 0 dmg.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `mJcJ21tzpm0` | `14.96s` | `145/4/2/4` | `145/4/2/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `mfv4I90ZWL4` | `15.03s` | `182/10/2/4` | `182/10/2/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `-ip4LDwDpeo` | `15.08s` | `115/10/5/4` | `115/10/5/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `BrtygvDbT_A` | `17.01s` | `196/6/4/4` | `96/6/4/4` | `0/0/0` | `0/0/0/0` | 100 | `11.7:dmg(-50) 15.0:dmg(-50)` |
| SLOW | `QQIYkIDfx-s` | `17.11s` | `37/8/6/2` | `37/8/6/2` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `Xuwvx3DljqA` | `17.19s` | `190/10/2/4` | `190/10/2/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| ★WR | `NmMx9s-77Qo` | `15.61s` | `164/6/3/3` | `164/6/3/3` | `0/0/0` | `0/0/0/0` | 0 | `—` |

#### `R109` Kronic Boost Room — `std=0.62s`, `spread=2.15s` (4.84s–6.99s, med `4.93s`)
- **WR `4.84s` (`-0.09s` vs med, rank `1/28`)** · Bank gap vs WR: `pass4 +37f` → `W3 +46f`
- **Mechanism:** *Entry-Stock-Gated Branch (PB=2 vs PB>=3 Viola Farm)* — When entering with `PB>=3` (10+ runs, including WR 4.84s), Zeni takes a -3 lava/enemy boost, spends 1 PB, grabs 2 Viola PBs (`net +1 PB`) in 4.84–4.94s. When entering at **`PB=2`** (`dbDYK6db_uo` 5.77s, `kAtr9cPRWQ4` 6.09s), he must stop for a 3rd Viola PB (`net +2 PB`), costing **+0.9–1.2s**.
- **Non-WR / Alternate Strat:** Keep `PB>=3` entering R109 (via R092 Cathedral Entrance +2 PB) to unlock the 4.84s direct boost + 2-PB sweep.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `GigbkkRLxFM` | `4.84s` | `266/20/6/4` | `263/20/6/5` | `0/0/1` | `0/0/0/2` | 3 | `2.8:drop_PBx1 4.3:dmg(-3) 4.5:sp_PB 6.1:drop_PBx1` |
| FAST ★WR | `NmMx9s-77Qo` | `4.84s` | `266/20/6/3` | `263/20/6/4` | `0/0/1` | `0/0/0/2` | 3 | `2.8:drop_PBx1 4.4:dmg(-3) 4.5:sp_PB 6.1:drop_PBx1` |
| FAST | `jnaGcFwpS-w` | `4.86s` | `264/20/7/4` | `261/20/7/5` | `0/0/1` | `0/0/0/2` | 3 | `2.7:drop_PBx1 4.3:dmg(-3) 4.5:sp_PB 6.1:drop_PBx1` |
| SLOW | `2YkZrf-i4zU` | `6.27s` | `266/15/5/4` | `271/15/5/4` | `0/0/1` | `5/0/0/1` | 0 | `2.7:drop_PBx1 5.4:small_Ex1(+5) 5.9:sp_PB` |
| SLOW | `Xuwvx3DljqA` | `6.41s` | `266/15/6/3` | `266/15/6/4` | `0/0/0` | `0/0/0/1` | 0 | `5.4:drop_PBx1` |
| SLOW | `mJcJ21tzpm0` | `6.99s` | `266/18/7/2` | `266/18/7/4` | `0/0/0` | `0/0/0/2` | 0 | `2.7:drop_PBx1 5.0:drop_PBx1` |

#### `R066` Crateria Kihunter Room — `std=0.57s`, `spread=2.06s` (5.29s–7.35s, med `5.42s`)
- **WR `5.42s` (`+0.00s` vs med, rank `13/26`)** · Bank gap vs WR: `pass4 +130f` → `W3 +130f`
- **Mechanism:** *Entry-Stock-Gated Branch (PB/E Drop Pickup) + Enemy Hit* — In all 14 Zeni runs, R047 already unlocked the return hatch (0 PB spent in R066!). Clean crossings take 5.29–5.56s (9/14 grab +1 PB from Sciser, 5/14 grab +20E). Slow runs (6.42–7.35s) either entered low E/PB and detoured for a Sciser PB or took a -5 hit.
- **Non-WR / Alternate Strat:** All 14 Zeni VODs beat our locked-hatch line (`609f`) by ~2.2s because Zeni uses the 2-PB R047 opening to unlock the R066 hatch upstream.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `Xuwvx3DljqA` | `5.29s` | `35/10/10/3` | `55/10/10/3` | `0/0/0` | `20/0/0/0` | 0 | `6.4:big_Ex1(+20)` |
| FAST | `LtkdQ0GGi-M` | `5.29s` | `5/6/7/4` | `25/6/7/4` | `0/0/0` | `20/0/0/0` | 0 | `6.6:big_Ex1(+20)` |
| FAST | `dbDYK6db_uo` | `5.29s` | `77/0/8/1` | `77/0/8/2` | `0/0/0` | `0/0/0/1` | 0 | `6.6:drop_PBx1` |
| SLOW | `mJcJ21tzpm0` | `6.86s` | `25/5/9/2` | `45/5/9/2` | `0/0/0` | `20/0/0/0` | 0 | `7.2:big_Ex1(+20)` |
| SLOW | `mfv4I90ZWL4` | `6.91s` | `34/2/7/0` | `54/2/6/1` | `0/1/0` | `20/0/0/1` | 0 | `6.9:drop_PBx1 7.0:sp_S 7.6:big_Ex1(+20)` |
| SLOW | `2YkZrf-i4zU` | `7.35s` | `40/0/7/3` | `35/0/7/4` | `0/0/0` | `0/0/0/1` | 5 | `2.9:dmg(-5) 7.8:drop_PBx1` |
| ★WR | `NmMx9s-77Qo` | `5.42s` | `50/7/4/2` | `50/7/4/3` | `0/0/0` | `0/0/0/1` | 0 | `6.6:drop_PBx1` |

#### `R070` Red Tower — `std=0.53s`, `spread=2.34s` (9.97s–12.31s, med `10.09s`)
- **WR `10.08s` (`-0.01s` vs med, rank `13/28`)** · Bank gap vs WR: `pass4 +65f` → `W3 +65f`
- **Mechanism:** *Entry-Stock-Gated Emergency PB Farm + Movement Error* — 12/14 runs are rock-solid at 9.97–10.15s (0 dmg, 0 drops). The 12.31s outlier (`mfv4I90ZWL4`, +2.24s) entered at **`PB=1`** (down a PB from his R060 Pancakes emergency farm!) and had to shoot a Beetom (`spend_M -> drop_PBx1`) to ensure `PB>=2` for Maridia Tube + Hi-Jump.
- **Non-WR / Alternate Strat:** Deterministic 10.0s descent whenever `PB>=2` is maintained.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `2YkZrf-i4zU` | `9.97s` | `27/0/9/4` | `27/0/9/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `GigbkkRLxFM` | `10.02s` | `69/1/9/4` | `69/1/9/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| FAST | `9tjlsUxt__E` | `10.03s` | `54/3/9/3` | `54/3/9/3` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `-ip4LDwDpeo` | `11.07s` | `49/4/9/4` | `49/4/9/4` | `0/0/0` | `0/0/0/0` | 0 | `—` |
| SLOW | `_hNRTBqbweQ` | `11.43s` | `109/1/6/0` | `107/1/6/1` | `0/0/0` | `0/0/0/1` | 2 | `9.1:dmg(-2) 10.0:drop_PBx1` |
| SLOW | `mfv4I90ZWL4` | `12.31s` | `46/2/8/1` | `46/1/8/2` | `1/0/0` | `0/0/0/1` | 0 | `9.5:sp_M 10.1:drop_PBx1` |
| ★WR | `NmMx9s-77Qo` | `10.08s` | `42/6/6/3` | `42/6/6/3` | `0/0/0` | `0/0/0/0` | 0 | `—` |

#### `R043` Caterpillar Room — `std=0.47s`, `spread=1.41s` (2.93s–4.34s, med `3.54s`)
- **WR `3.86s` (`+0.32s` vs med, rank `23/28`)** · Bank gap vs WR: `pass4 -15f` → `W3 -15f`
- **Mechanism:** *Execution / Enemy Hit (Descent into Alpha PB)* — Fast runs descend cleanly and spend 1 Super at 4.7s (~2.95–2.96s). WR (`3.86s`, +0.37s vs med) had a slightly slower descent; worst outlier (`kAtr9cPRWQ4`, 6.09s) took a -40 enemy hit on the drop.
- **Non-WR / Alternate Strat:** Non-WR VODs (`dbDYK6db_uo` 2.95s, `9tjlsUxt__E` 2.96s, `-0Z5D8DJmOg` 2.96s) beat WR by 0.90s via cleaner continuous wall/platform drop.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `8NafAkVwBo8` | `2.93s` | `157/7/4/0` | `157/7/3/0` | `0/1/0` | `0/0/0/0` | 0 | `4.7:sp_S` |
| FAST | `jnaGcFwpS-w` | `2.95s` | `157/9/4/0` | `157/9/3/0` | `0/1/0` | `0/0/0/0` | 0 | `4.7:sp_S` |
| FAST | `mJcJ21tzpm0` | `2.95s` | `157/7/4/0` | `157/7/3/0` | `0/1/0` | `0/0/0/0` | 0 | `4.7:sp_S` |
| SLOW | `QQIYkIDfx-s` | `4.19s` | `152/9/4/0` | `152/9/3/0` | `0/1/0` | `0/0/0/0` | 0 | `6.0:sp_S` |
| SLOW | `wAcNBWtRDv0` | `4.23s` | `157/10/4/0` | `157/10/3/0` | `0/1/0` | `0/0/0/0` | 0 | `5.9:sp_S` |
| SLOW | `oae_m30-cfI` | `4.34s` | `157/7/4/0` | `157/7/3/0` | `0/1/0` | `0/0/0/0` | 0 | `6.1:sp_S` |
| ★WR | `NmMx9s-77Qo` | `3.86s` | `157/9/4/0` | `157/9/3/0` | `0/1/0` | `0/0/0/0` | 0 | `5.6:sp_S` |

#### `R035` Early Supers Room — `std=0.35s`, `spread=1.83s` (15.06s–16.89s, med `15.13s`)
- **WR `15.08s` (`-0.05s` vs med, rank `4/27`)** · Bank gap vs WR: `pass4 +112f` → `W3 +39f`
- **Mechanism:** *Execution Error / Drop RNG (Mockball + Flyer)* — 12/13 runs cluster tightly at 15.06–15.16s (all taking -10 dmg from the flyer; 8/13 roll +2M drop, 5/13 roll +5/+10E). The single 16.89s outlier (`0sm2rKllXGg`) is a missed mockball/turnaround (+1.76s).
- **Non-WR / Alternate Strat:** Almost completely deterministic when mockball lands cleanly; the only real RNG is whether the flyer drops +2M (helps R38–52 missile buffer) vs +5/10E.

| Tier | VOD | RTA | Entry E/M/S/PB | Exit E/M/S/PB | Spent M/S/PB | Got E/M/S/PB | Dmg | Parsed Events |
|---|---|---:|---|---|---|---|---:|---|
| FAST | `-ip4LDwDpeo` | `15.06s` | `199/0/0/0` | `199/0/5/0` | `0/0/0` | `10/0/5/0` | 10 | `6.4:dmg(-10) 8.8:small_Ex2(+10) 15.6:S_plus_5` |
| FAST | `Xuwvx3DljqA` | `15.06s` | `199/0/0/0` | `199/0/5/0` | `0/0/0` | `10/0/5/0` | 10 | `6.2:dmg(-10) 8.7:small_Ex2(+10) 15.5:S_plus_5` |
| FAST | `8NafAkVwBo8` | `15.06s` | `199/0/0/0` | `194/0/5/0` | `0/0/0` | `5/0/5/0` | 10 | `6.4:dmg(-10) 8.8:small_Ex1(+5) 15.6:S_plus_5` |
| SLOW | `DaGTcalWMFQ` | `15.26s` | `199/0/0/0` | `199/0/5/0` | `0/0/0` | `10/0/5/0` | 10 | `6.7:dmg(-10) 9.2:small_Ex2(+10) 16.0:S_plus_5` |
| SLOW | `xiWpM6f27O8` | `15.47s` | `199/0/0/0` | `189/2/5/0` | `0/0/0` | `0/2/5/0` | 10 | `6.3:dmg(-10) 9.1:drop_Mx1 15.9:S_plus_5` |
| SLOW | `0sm2rKllXGg` | `16.89s` | `199/0/0/0` | `199/0/5/0` | `0/0/0` | `10/0/5/0` | 10 | `8.2:dmg(-10) 10.8:small_Ex2(+10) 17.5:S_plus_5` |
| ★WR | `NmMx9s-77Qo` | `15.08s` | `199/0/0/0` | `189/2/5/0` | `0/0/0` | `0/2/5/0` | 10 | `6.3:dmg(-10) 8.8:drop_Mx1 15.6:S_plus_5` |

## 3. Cross-Run Economy & Cascade Analysis

### A. Key Economy Boundary Profiles Across All VODs

| Boundary | Exit E med (min–max) [WR] | Exit M med (min–max) [WR] | Exit S med (min–max) [WR] | Exit PB med (min–max) [WR] |
|---|---|---|---|---|
| `R039` Green Hill Zone | 189 (184–199) [**189**] | 9 (5–10) [**9**] | 3 (3–4) [**3**] | 0 (0–0) [**0**] |
| `R052` Basement (Pre-Phantoon) | 137 (117–157) [**152**] | 13 (9–14) [**13**] | 1 (1–2) [**2**] | 2 (1–2) [**1**] |
| `R053` Phantoon's Room | 172 (27–199) [**192**] | 8 (0–15) [**0**] | 4 (0–5) [**1**] | 5 (2–5) [**4**] |
| `R058` Attic | 157 (86–199) [**162**] | 4 (0–10) [**4**] | 7 (3–9) [**4**] | 3 (0–4) [**2**] |
| `R068` Caterpillar (Post-WS) | 59.5 (25–117) [**50**] | 3.5 (0–11) [**6**] | 9 (4–10) [**6**] | 3 (0–4) [**3**] |
| `R092` Cathedral Entrance | 294 (289–299) [**299**] | 5 (1–12) [**11**] | 7 (3–9) [**3**] | 3 (2–4) [**3**] |
| `R100` Bat Cave (Return) | 297 (295–297) [**297**] | 15 (10–15) [**15**] | 8 (5–10) [**8**] | 4 (2–5) [**3**] |
| `R109` Kronic Boost | 263 (251–276) [**263**] | 17.5 (15–20) [**20**] | 6 (4–8) [**6**] | 5 (4–5) [**4**] |
| `R121` LN Farming (Pre-Ridley) | 240 (160–299) [**211**] | 19 (15–20) [**20**] | 9 (7–10) [**10**] | 5 (4–5) [**4**] |
| `R122` Ridley's Room | 194.5 (90–280) [**196**] | 6 (2–14) [**6**] | 3 (0–6) [**3**] | 4 (1–5) [**2**] |
| `R142` Kraid Room | 137.5 (78–263) [**138**] | 9 (1–15) [**7**] | 7 (3–10) [**6**] | 5 (4–5) [**5**] |
| `R146` Baby Kraid (Return) | 137 (74–259) [**134**] | 4 (1–12) [**2**] | 10 (7–10) [**10**] | 5 (4–5) [**5**] |
| `R158` Botwoon's Room | 234 (126–299) [**195**] | 10 (1–20) [**19**] | 5 (2–10) [**5**] | 4 (2–5) [**3**] |
| `R159` Botwoon E-Tank | 399 (399–399) [**399**] | 15 (10–20) [**20**] | 5 (2–10) [**5**] | 5 (3–5) [**5**] |
| `R163` Draygon's Room | 183.5 (141–304) [**179**] | 3.5 (0–11) [**6**] | 3 (1–8) [**3**] | 4 (2–5) [**4**] |

### B. Five Proven Mechanistic Economy Cascades (Upstream Stock → Downstream Time)

Because `N = 14` VODs can produce small-sample spurious correlations across distant unrelated rooms, we separate **proven causal game-mechanic cascades** (verified in exact event traces) from statistical screening hits:

1. **Cascade #1 — Phantoon Super-Drop Starvation (`R053 → R058 → R068 → R095 → R100`, ~6.0s WR Tax!)**:
   - `40:22 WR` exited `R053` Phantoon with **`S=1` (`got_S=0`, dead last out of 14 runs; median exit is `S=4`)**.
   - **R068 Caterpillar**: Runs entering `S>=8` (`dbDYK6db_uo` 11.12s, `-0Z5D8DJmOg` 11.21s) **skip Cacatac farming**, saving **1.5–1.8s** over WR (`12.65s`, enters `S=4`).
   - **R095 Bubble Mountain**: Runs entering `S>=6` (`-ip4LDwDpeo` 4.39s, `k_YR4THHWxE` 4.53s) **skip all farming**, saving **2.60s** over WR (`6.99s`, enters `S=2`).
   - **R100 Bat Cave**: WR entered at `S=2` and had to farm `+6S`, taking **`6.57s` (Rank 14/14!)** vs `S>=5` runs (`0sm2rKllXGg` 4.64s, `k_YR4THHWxE` 4.68s) — another **+1.93s tax**!
   - **Total cascade cost inside WR:** ~**6.0 seconds** of downstream Super starvation from one bad Phantoon death-drop roll.

2. **Cascade #2 — Attic Damage → Bowling Survival Emergency Farm (`R058 → R060 → R070`, up to +11.3s!)**:
   - Bowling Alley (`R062`) inflicts a mandatory **120 HP** spike cost. Exiting `R058` Attic below `E≈135` makes `R062` lethal.
   - In `mfv4I90ZWL4`, an `R058` Attic disaster (`80 dmg`, `13.88s`, `+4.02s`) left `E=86` -> forced a **PB emergency farm in `R060` Pancakes** (`7.87s`, **`+5.07s`**, burning PB to `0`) -> left `PB=1` entering `R070` Red Tower -> forced a **Beetom PB farm** (`12.31s`, **`+2.24s`**) = **`+11.33s` total cascade**!
   - Secondary link: `R053` Phantoon `out_E` also correlates with `R056` WS West Super (`r = -0.76`, low-E mean `9.14s` vs high-E `8.70s`, `+0.44s`), as injured exits take a slower safe pickup line.

3. **Cascade #3 — Upper Norfair PB/Super Supply → Lower Norfair & Ridley (`R092/R100 → R109 → R121 → R122`, +7.7s Swing!)**:
   - **`R109` Kronic Boost**: Entering with `PB=2` (`dbDYK6db_uo` 5.77s, `kAtr9cPRWQ4` 6.09s) forces a 3-Viola PB farm (`+0.9–1.2s`) vs `PB>=3` (`4.84–4.94s`).
   - **`R121 → R122` Ridley**: Entering Ridley with **`S=10` (`n=5`) averages `63.21s` vs `S<10` (`n=9`) averaging `70.92s` (`r = -0.59`, `+7.71s`!)**. Combining `S=10` AND `PB=5` delivers **60.78–62.58s** (up to **3.05s faster than WR's 4-PB `63.83s`**!).

4. **Cascade #4 — Botwoon PB & Draygon HP → Post-Boss Refills (`R158 → R159` and `R163 → R173`, up to +10.8s!)**:
   - **`R158 → R159`**: WR exited `R158` Botwoon with `PB=3` (`got_PB=0`), forcing him to farm 2 Puyo PBs in `R159` (`17.54s`, **Rank 14/14, `+1.73s` vs median**). Exiting Botwoon with `PB>=4` hits `15.72–15.81s` cleanly.
   - **`R163 → R173` Red Fish**: Exiting Draygon + Everest at `E>=115` skips the PB and Zebbo farm (`GigbkkRLxFM` **5.79s**, 0 PB; `-1.13s` vs WR `6.92s`). Dropping to `E=34` (`BrtygvDbT_A`) triggers a **9.06s emergency Zebbo farm** (`15.98s`).

5. **Cascade #5 — Tourian Metroid Super Continuity (`R185 → R186 → R187 → R188`, +3–4s Swing)**:
   - Maintaining `S=8–10` through `R185–R188` lets Zeni shatter Metroids with 1–2 Supers (`R187` `GigbkkRLxFM` **6.56s**; `R188` `kAtr9cPRWQ4` **6.11s**). Dropping to `S<=4` forces 8–11 Missile grinds (`R187` 9.57–10.55s; `R186` 5.47–6.59s) — costing **+3–4s**.

### C. Quantitative Downstream Conditional Splits (All Screening Hits: `r ≤ −0.45`, `lo − hi ≥ 0.40s`)

| Upstream Boundary | Resource | Downstream Room | Pearson `r` | Split Threshold | Low-Stock Mean (n) | High-Stock Mean (n) | **Lo − Hi Mean** | Lo − Hi Med | Causal Verdict |
|---|---|---|---:|---|---:|---:|---:|---:|---|
| `R121` LN Farming (Pre-Ridley) | `out_S` | `R122` Ridley's Room | `-0.54` | `<=9 vs >9` | 69.42s (19) | 62.86s (9) | **`+6.56s`** | `+6.79s` | **Direct Causal** |
| `R068` Caterpillar (Post-WS) | `out_PB` | `R110` Lava Dive Room | `-0.47` | `<3 vs >=3` | 8.71s (8) | 6.87s (20) | **`+1.85s`** | `-0.00s` | Indirect / Small-N* |
| `R100` Bat Cave (Return) | `out_PB` | `R110` Lava Dive Room | `-0.49` | `<4 vs >=4` | 8.36s (10) | 6.85s (18) | **`+1.51s`** | `+0.05s` | Indirect / Small-N* |
| `R158` Botwoon's Room | `out_PB` | `R159` Botwoon Energy Tank Room | `-0.52` | `<4 vs >=4` | 16.94s (12) | 15.84s (15) | **`+1.10s`** | `+0.48s` | **Direct Causal** |
| `R068` Caterpillar (Post-WS) | `out_S` | `R100` Bat Cave | `-0.60` | `<9 vs >=9` | 6.11s (12) | 5.04s (15) | **`+1.07s`** | `+1.60s` | **Direct Causal** |
| `R159` Botwoon E-Tank | `out_PB` | `R194` Rinka Shaft | `-0.49` | `<5 vs >=5` | 17.77s (12) | 16.85s (16) | **`+0.92s`** | `+0.34s` | Indirect / Small-N* |
| `R158` Botwoon's Room | `out_E` | `R159` Botwoon Energy Tank Room | `-0.49` | `<234 vs >=234` | 16.79s (13) | 15.90s (14) | **`+0.89s`** | `+0.06s` | Indirect / Small-N* |
| `R122` Ridley's Room | `out_M` | `R147` Warehouse Kihunter Room | `-0.45` | `<6 vs >=6` | 4.02s (9) | 3.14s (19) | **`+0.88s`** | `+0.50s` | Indirect / Small-N* |
| `R058` Attic | `out_S` | `R100` Bat Cave | `-0.49` | `<7 vs >=7` | 5.98s (12) | 5.15s (15) | **`+0.83s`** | `+1.52s` | Indirect / Small-N* |
| `R092` Cathedral Entrance | `out_S` | `R100` Bat Cave | `-0.48` | `<6.5 vs >=6.5` | 5.87s (13) | 5.08s (13) | **`+0.78s`** | `+1.55s` | Indirect / Small-N* |
| `R068` Caterpillar (Post-WS) | `out_M` | `R100` Bat Cave | `-0.50` | `<3 vs >=3` | 5.97s (11) | 5.20s (16) | **`+0.77s`** | `+1.51s` | Indirect / Small-N* |
| `R058` Attic | `out_E` | `R060` Pancakes and Wavers Room | `-0.61` | `<157 vs >=157` | 3.60s (13) | 2.84s (15) | **`+0.77s`** | `-0.01s` | **Direct Causal** |
| `R053` Phantoon's Room | `out_S` | `R055` Wrecked Ship Main Shaft | `-0.49` | `<4 vs >=4` | 5.12s (10) | 4.49s (18) | **`+0.64s`** | `+0.44s` | Indirect / Small-N* |
| `R142` Kraid Room | `out_M` | `R147` Warehouse Kihunter Room | `-0.51` | `<9 vs >=9` | 3.76s (13) | 3.13s (15) | **`+0.63s`** | `+0.40s` | Indirect / Small-N* |
| `R121` LN Farming (Pre-Ridley) | `out_M` | `R153` Fish Tank | `-0.46` | `<19 vs >=19` | 2.97s (13) | 2.38s (15) | **`+0.59s`** | `+0.07s` | Indirect / Small-N* |
| `R039` Green Hill Zone | `out_M` | `R059` West Ocean | `-0.52` | `<9 vs >=9` | 12.70s (8) | 12.11s (20) | **`+0.59s`** | `+0.10s` | Indirect / Small-N* |
| `R052` Basement (Pre-Phantoon) | `out_M` | `R059` West Ocean | `-0.62` | `<13 vs >=13` | 12.70s (8) | 12.11s (20) | **`+0.59s`** | `+0.10s` | Indirect / Small-N* |
| `R053` Phantoon's Room | `out_E` | `R056` Wrecked Ship West Super Room | `-0.64` | `<172 vs >=172` | 9.23s (14) | 8.71s (14) | **`+0.52s`** | `+0.67s` | **Direct Causal** |
| `R058` Attic | `out_PB` | `R066` Crateria Kihunter Room | `-0.45` | `<3 vs >=3` | 5.95s (10) | 5.51s (16) | **`+0.43s`** | `+0.43s` | Indirect / Small-N* |
| `R058` Attic | `out_M` | `R100` Bat Cave | `-0.50` | `<4 vs >=4` | 5.75s (12) | 5.33s (15) | **`+0.43s`** | `+1.41s` | Indirect / Small-N* |
| `R039` Green Hill Zone | `out_M` | `R072` Below Spazer | `-0.45` | `<9 vs >=9` | 6.47s (8) | 6.05s (19) | **`+0.43s`** | `+0.17s` | Indirect / Small-N* |
| `R052` Basement (Pre-Phantoon) | `out_M` | `R072` Below Spazer | `-0.52` | `<13 vs >=13` | 6.47s (8) | 6.05s (19) | **`+0.43s`** | `+0.17s` | Indirect / Small-N* |
| `R068` Caterpillar (Post-WS) | `out_PB` | `R070` Red Tower | `-0.48` | `<3 vs >=3` | 10.59s (8) | 10.17s (20) | **`+0.41s`** | `+0.15s` | Indirect / Small-N* |

*`Indirect / Small-N` flags correlations driven by shared run-quality confounds or 2–3 outlier VODs rather than a direct weapon/HP gate (e.g., `R142 out_PB -> R194` is separated by 50 rooms and full Metroid refills).*

### D. RNG Variance Budget by Segment

| Segment | Rows | `Σ σ²` (s²) | **% Total Var** | Indep `√Σσ²` | Empirical Seg Std | Emp Spread | SoB | Sum(Med) | WR − Med | WR − SoB | P4 / W3 Gap vs WR | #1 Variance Driver |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **W0 · Ceres** | `R002–011` | 0.55 | **0.3%** | 0.74s | 0.69s | 3.38s | 49.4s | 50.8s | `-0.72s` | `+0.61s` | `-78` / `-78f` | `R009` Magnet Stairs Room (`σ=0.64s`) |
| **W1 · Crateria & Bombs** | `R012–030` | 3.85 | **2.0%** | 1.96s | 1.89s | 6.45s | 164.7s | 166.1s | `+1.84s` | `+3.24s` | `-398` / `-539f` | `R027` Bomb Torizo Room (`σ=1.46s`) |
| **W2 · Brinstar & Alpha PB** | `R031–048` | 5.09 | **2.6%** | 2.26s | 2.38s | 8.89s | 159.1s | 161.9s | `+2.84s` | `+5.63s` | `-55` / `-114f` | `R048` The Moat (`σ=1.69s`) |
| **W3 · Wrecked Ship & Gravity** | `R049–068` | 49.12 | **25.2%** | 7.01s | 7.10s | 33.28s | 200.4s | 214.6s | `-7.99s` | `+6.18s` | `+770` / `+688f` | `R053` Phantoon's Room (`σ=6.51s`) |
| **W4 · Red Tower & Upper Norfair** | `R069–108` | 8.83 | **4.5%** | 2.97s | 3.00s | 12.08s | 210.9s | 220.3s | `+2.07s` | `+11.44s` | `+980` / `+1018f` | `R095` Bubble Mountain (`σ=1.46s`) |
| **W5 · Lower Norfair & Ridley** | `R109–135` | 53.26 | **27.4%** | 7.30s | 7.65s | 28.27s | 247.1s | 263.3s | `-0.86s` | `+15.38s` | `+2111` / `+1442f` | `R122` Ridley's Room (`σ=6.37s`) |
| **W6 · Kraid & Return** | `R136–151` | 3.19 | **1.6%** | 1.79s | 2.42s | 10.60s | 82.2s | 85.6s | `+1.70s` | `+5.00s` | `+304` / `+143f` | `R148` Warehouse Zeela Room (`σ=0.97s`) |
| **W7 · Maridia & Draygon** | `R152–173` | 24.48 | **12.6%** | 4.95s | 4.07s | 17.36s | 143.9s | 151.6s | `+1.54s` | `+9.27s` | `+1624` / `+993f` | `R163` Draygon's Room (`σ=3.24s`) |
| **W8 · Tourian & Escape** | `R174–202` | 46.23 | **23.8%** | 6.80s | 8.13s | 34.73s | 466.6s | 478.4s | `+0.67s` | `+12.39s` | `-699` / `-475f` | `R195` Mother Brain Room (`σ=6.21s`) |
| **TOTAL (R002–R202)** | `201 rows` | **194.60** | **100.0%** | **13.95s** | **10.00s** | **50.41s** | `1724.3s` | `1792.4s` | **`+1.07s`** | **`+69.13s`** | `+4550` / `+3069f` | `R122/R053/R195` |

- **Covariance Insight (Empirical vs Independent Std)**: Across all 201 rooms, independent room sum predicts `√Σσ² = 13.95s`, yet the empirical std of total normalized run time across these 28 sub-41 VODs is only **`10.00s`**! Why? **Collider/survivorship selection (`< 41:00` cutoff)**: a run that eats a +12s bad Phantoon only finishes sub-41 if it gets a fast Ridley + fast MB! Conversely, positive within-segment cascade covariance (`emp_sd > √Σσ²`) appears in **W5 · Lower Norfair & Ridley** (`emp 7.65s > indep 7.30s`), **W6 · Kraid & Return** (`emp 2.42s > indep 1.79s`), **W8 · Tourian & Escape** (`emp 8.13s > indep 6.80s`) — showing where bad RNG/stock snowballs across adjacent rooms (e.g. LN PB/Super starvation → Ridley + Wasteland; Tourian Super starvation → Metroids + MB).

## 4. Strategic Wave 4 Recommendations (Re-Classifying `plan.md` Candidates)

Post-Wave 3 (`prkd_v13_pass5_rows (complete)`), our matched total is **`148,150f`** (`+3069f` vs WR room sum `145,081f`). Closing the final `~2,100–2,800f` to break `40:22` cleanly requires splitting Wave 4 work by **variance regime** rather than treating every `+100f` WR gap equally:

### Track 1 — Pure Deterministic Gains (Zeni Spread `≤ 1.05s`, Reliable Win Every Seed)

Zero RNG excuses: Zeni runs the exact same line across all 14 VODs. High-ROI movement/stock-gate fixes:

| Row | Room | W3 Matched Gap | P4 Gap | Zeni Spread (`std`) | WR vs Med | Action / Dependency |
|---:|---|---:|---:|---:|---:|---|
| `R052` | Basement | **`+226f`** | `+211f` | 0.58s (`0.15s`) | `-0.08s` | Requires `S>=2` entering R052 (via R039/R045 Super supply) to open eye door with 1 Super instead of 3 Missiles (`-211f`). |
| `R092` | Cathedral Entrance | **`+97f`** | `+101f` | 0.83s (`0.25s`) | `-0.04s` | Fire 3 Missiles at both Dessgeegas on entry (`14/14 +2 PB`) + tighter run (`-97f`, also feeds R109!). |
| `R105` | Double Chamber | **`+92f`** | `+92f` | 0.98s (`0.22s`) | `-0.06s` | Trace `mfv4I90ZWL4` @1160.4s (`4.41s`). |
| `R108` | Volcano Room | **`+90f`** | `+90f` | 0.85s (`0.17s`) | `-0.11s` | Trace `mJcJ21tzpm0` @1172.5s (`7.32s`). |
| `R074` | Below Spazer | **`+87f`** | `+87f` | 0.65s (`0.14s`) | `+0.00s` | Cleaner westbound drop + Cacatac Super (`-87f` settled including R073 30f carry, requires `E>=30`). |
| `R044` | Alpha Power Bomb Room | **`+71f`** | `+81f` | 0.17s (`0.04s`) | `+0.05s` | Faster contact line (`9tjlsUxt__E@504s`, `±0.11s`) once R031–R039 carries healthier HP (`E>=120`). |
| `R071` | Skree Boost Room | **`+59f`** | `+59f` | 0.21s (`0.06s`) | `-0.10s` | Faster Skree boost & landing (`-59f`). |
| `R093` | Cathedral | **`+56f`** | `+56f` | 0.86s (`0.27s`) | `-0.05s` | Direct Cathedral line once `M>=4, S>=6` arrives (`-56f`). |
| `R152` | Main Street | **`+47f`** | `+47f` | 0.23s (`0.05s`) | `+0.05s` | Tighter Main Street speed carry into R153 Fish Tank (`0sm2rKllXGg@1681s`, `±0.11s`, `-48f`). |
| `R172` | Mt. Everest | **`+47f`** | `+47f` | 0.65s (`0.12s`) | `+0.01s` | Crab shinespark (`E>=88` from Draygon, `-47f`). |
| `R054` | Basement | **`+43f`** | `+37f` | 0.96s (`0.21s`) | `+0.01s` | Tighter Phantoon exit tunnel (`-ip4LDwDpeo@672s`, `±0.11s`, `-43f`). |
| `R104` | Wave Beam Room | **`+41f`** | `+36f` | 0.16s (`0.04s`) | `-0.02s` | Trace `QQIYkIDfx-s` @1145.0s (`8.39s`). |
| `R120` | Plowerhouse Room | **`+41f`** | `+57f` | 1.01s (`0.35s`) | `-0.01s` | Tighter Plowerhouse crossing (`-61f`, preserve HP for R121). |
| `R124` | Plowerhouse Room | **`+39f`** | `+27f` | 0.43s (`0.11s`) | `+0.32s` | Trace `_hNRTBqbweQ` @1441.0s (`3.28s`). |
| `R098` | Speed Booster Room | **`+36f`** | `+12f` | 0.15s (`0.03s`) | `+0.02s` | Trace `_hNRTBqbweQ` @1097.8s (`8.50s`). |
| `R112` | Main Hall | **`+34f`** | `+34f` | 0.70s (`0.12s`) | `+0.00s` | Trace `kAtr9cPRWQ4` @1215.5s (`11.76s`). |
| `R026` | Flyway | **`+31f`** | `+31f` | 0.45s (`0.10s`) | `+0.03s` | Trace `k_YR4THHWxE` @274.7s (`3.28s`). |
| `R117` | Red Kihunter Shaft | **`+31f`** | `+148f` | 0.57s (`0.12s`) | `+0.08s` | Trace `ImFCWj415j4` @1288.5s (`15.72s`). |

> **Track 1 deterministic pool (top 18 rooms):** **`+1,168f` (`19.5s`)** of zero-RNG upside!

### Track 2 — Bot-Advantage RNG Rooms (Lookahead & RNG Manipulation Beat Human Median AND WR!)

High human variance rooms where our rollout/search bot has an **asymmetric superhuman advantage** (exact RNG alignment, pre-kill death-drop scouting, frame-perfect boss locks):

| Row | Room | Zeni Std / Spread | W3 Gap vs WR | Bot Superpower Strategy |
|---:|---|---:|---:|---|
| `R158` | Botwoon's Room | `0.78s` / `2.63s` | `+559f` | Wave-only SBA 1-cycle (`1,263f` already built in `combat/botwoon.py` -> `-187f` to `-400f`) + death-drop scout for `PB>=4` (prevents WR's `+1.73s` R159 Puyo farm!). Check net RTA vs `0x1007` pause tax. |
| `R122` | Ridley's Room | `6.37s` / `27.88s` | `+108f` | **Biggest single boss upside**: enter with **`S=10, PB=5`** (via R109+R121), align RNG for 5-PB + 10-Super lock (`60.78–61.28s` in non-WR Zeni VODs = **`-183f` faster than WR**, **`-380f` faster than W3**!). |
| `R163` | Draygon's Room | `3.24s` / `14.70s` | `+188f` | 2-spark / early 2-PB kill (`BrtygvDbT_A` `42.88s` = **`-161f` faster than WR**, **`-348f` faster than W3**!) + exit `E>=115` to keep R172 spark and R173 0-PB skip. |
| `R053` | Phantoon's Room | `6.51s` / `22.54s` | `+120f` | Align R052 RNG for **40.6s fast-fast pattern** AND scout death drops for `S>=4, PB>=4, E>=185` — beats WR's time AND dodges WR's `6.0s` Super-starvation cascade! |
| `R058` | Attic | `1.00s` / `4.79s` | `+102f` | PB-opener Attic (`2YkZrf-i4zU` `9.09s`, `871f` WR vs `973f` W3 = `-102f`), exiting `E>=165` to avoid Bowling survival farm. |
| `R195` | Mother Brain Room | `6.21s` / `23.36s` | `-101f` | Mother Brain 1+2 pattern/ketchup/ring alignment: `GigbkkRLxFM` `241.39s` beats WR `~243.4s` by `-120f` and median `245.84s` by `-267f`! |
| `R185` | Metroid Room 1 | `1.00s` / `4.03s` | `-227f` | Metroid 1–4 (`R185–R188`) drop & freeze-pattern manipulation: WR lost `+2.09s` in R185 alone (`10.77s` vs `7.67s` gold) and `+1.51s` in R187 (`8.07s` vs `6.56s` gold)! |
| `R121` | Lower Norfair Farming Room | `1.06s` / `3.73s` | `-12f` | Pre-Ridley Zebbo/Viola RNG scout to exit `PB=5, S=10, E>=220` in `~7.44s` (`GigbkkRLxFM`) instead of `8.25–11.08s`. |
| `R027` | Bomb Torizo Room | `1.46s` / `5.24s` | `+27f` | Bomb Torizo quick-kill pattern alignment (`31.55s` gold, 7M cycle) — already improved `-49f` in W3. |

### Track 3 — WR-Luck Traps (Do NOT Overfit Single-Seed Search to 40:22 WR!)

Rooms where `40:22 WR` hit top-decile RNG or an unusually risky line. Evaluate our bot against **Zeni median & Gold**, not WR on an unaligned seed:

| Row | Room | WR − Median | WR Rank | Why It's a Trap & What to Do Instead |
|---:|---|---:|---:|---|
| `R053` | Phantoon's Room | **`-8.88s`** | 6/28 | WR hit a **~28% fast-fast pattern (`-7.44s` vs median)**! Trying to match `2,665f` on an arbitrary R052 RNG seed is impossible — only compare against `2,665f` *after* R052 RNG alignment, and NEVER copy WR's `S=1` exit stock! |
| `R122` | Ridley's Room | **`-2.58s`** | 12/28 | WR pulled `63.83s` (`-2.58s` vs median) despite entering with only **`PB=4`** (other 4-PB runs averaged `70.1s`!). Don't copy WR's 4-PB entry — supply **`PB=5, S=10`** instead. |
| `R195` | Mother Brain Room | **`~-2.72s`** | est ~3/13 | WR's `~243.4s` (`14,764f`) is **`~2.5s` luckier than median (`245.84s`)**; don't burn search budget chasing 30f on a bad MB2 ring seed without aligning entry RNG. |
| `R118` | Wasteland | **`-0.68s`** | 2/28 | WR is **Rank 1/14 (`13.79s`, `-0.64s` vs median)** via a risky `-50` contact damage boost (`57` vs `37` dmg). Only copy if entering `E>=120` before Metal Pirates. |
| `R060` | Pancakes and Wavers Room | **`-0.46s`** | 3/28 | WR is **Rank 3/14 (`2.35s`, `-0.45s` vs median)** with a free lucky `+3M` Waver drop on the run. Don't expect +3M here on every seed. |
| `R179` | Parlor and Alcatraz | **`-0.05s`** | 1/28 | WR is **Rank 1/14 (`3.18s`)**; while deterministic for a bot, `28%` of human runs lose +2.0s here — verify entry speed carry from R178. |
| `R202` | Landing Site | **`-0.60s`** | 6/28 | **Accounting Trap + WR Luck**: `PRKD_WR_ROOMS.csv` `wr_f=174f` stops at first boarding pose while our bank ledger includes `~640f` of ship takeoff (`819f`); also WR's `13.54s` RTA is `-0.56s` faster than median `14.10s`. Always compare matched boarding-pose frames! |

### Track 4 — Alternative Zeni Lines (Proven Non-WR Strats Faster/Cleaner Than 40:22 WR)

These lines appear in **other ShinyZeni sub-41 VODs** and directly beat `40:22 WR` — our highest-leverage blueprint for going *sub*-40:22:

| Row | Room | Reference VOD | Non-WR Time | **Gain vs WR** | Alternate Strat Summary |
|---:|---|---|---:|---:|---|
| `R185` | Metroid Room 1 | `GigbkkRLxFM` @2044.9s | **7.67s** | **`-3.10s (-186f)`** | 1M + 1S clean freeze-shatter (`+90E +11M +4S`) vs WR's messy 3-Super `10.77s`. |
| `R122` | Ridley's Room | `dbDYK6db_uo` @1359.5s | **60.78s** | **`-3.05s (-183f)`** | **5-PB + 10-Super Ridley** (`in=268/20/10/5`) vs WR's 4-PB `63.83s` (`oae_m30-cfI` also hits `61.28s`!). |
| `R163` | Draygon's Room | `BrtygvDbT_A` @1784.9s | **42.88s** | **`-2.68s (-161f)`** | **Early 2-PB, 9-Missile Draygon** (`29.5s -57`, `32.8s PB`, `34.2s -64`) — skips 6-Missile volley! |
| `R095` | Bubble Mountain | `-ip4LDwDpeo` @1064.6s | **4.39s** | **`-2.60s (-156f)`** | **Zero-farm Bubble Mountain** (`in S>=6`, `k_YR4THHWxE` `4.53s`) vs WR's `6.99s` (`in S=2`). |
| `R130` | Three Musketeers' Room | `GigbkkRLxFM` @1494.0s | **9.30s** | **`-2.28s (-137f)`** | **Single-hit (`56 dmg`) Three Musketeers** (`oae_m30-cfI` `9.30s`) vs WR's double-hit `11.58s` (`106 dmg`). |
| `R100` | Bat Cave | `0sm2rKllXGg` @1104.6s | **4.64s** | **`-1.93s (-116f)`** | **Stocked Bat Cave (`in S>=5`)** (`k_YR4THHWxE` `4.68s`) vs WR's `6.57s` (`in S=2`, Rank 14/14!). |
| `R159` | Botwoon Energy Tank Room | `mfv4I90ZWL4` @1740.7s | **15.72s** | **`-1.82s (-109f)`** | **No-PB-farm Botwoon E-Tank** (`in PB>=4` from Botwoon) vs WR's `17.54s` (`in PB=3`, farmed 2 Puyos!). |
| `R045` | Caterpillar Room | `BrtygvDbT_A` @516.0s | **16.11s** | **`-1.74s (-104f)`** | **Single-Cacatac (`+1S`, 0 dmg) Caterpillar climb** (`dbDYK6db_uo` `16.11s`) vs WR's hit + 2nd Cacatac `17.85s`. |
| `R068` | Caterpillar Room | `dbDYK6db_uo` @848.7s | **11.12s** | **`-1.53s (-92f)`** | **Zero-farm Caterpillar return (`in S>=8`)** (`-0Z5D8DJmOg` `11.21s`) vs WR's `12.65s` (`in S=4`). |
| `R187` | Metroid Room 3 | `GigbkkRLxFM` @2061.3s | **6.56s** | **`-1.51s (-91f)`** | **2-Super (`0M + 2S`) Metroid 3** (`in S=10`) vs WR's `4M + 1S` `8.07s`. |
| `R173` | Red Fish Room | `GigbkkRLxFM` @1899.0s | **5.79s** | **`-1.13s (-68f)`** | **Zero-PB, Zero-farm Red Fish (`in E=139`)** vs WR's 1-PB `6.92s` (`in E=66`). |
| `R142` | Kraid Room | `dbDYK6db_uo` @1603.3s | **20.58s** | **`-0.98s (-59f)`** | **Fast Kraid** (`ImFCWj415j4` `20.63s`, `-0Z5D8DJmOg` `20.67s`) vs WR's `21.56s` (Rank 14/14!). |
| `R058` | Attic | `2YkZrf-i4zU` @712.1s | **9.09s** | **`-0.58s (-35f)`** | **`2M + 3S + 1PB` Attic** (recovers `+2M +1S`) vs WR's `8M + 2S + 1PB` `9.67s`. |

> **Bottom line for Wave 4:** Combining **Track 1 deterministic gains** (`~1,200f`) + **Track 2/4 economy-unlocked & bot-advantage boss/room lines** (`R052/R058/R066` early econ `-450f`, `R095/R100` Super continuity `-350f`, `R122` 5-PB Ridley `-300f`, `R158` 1-cycle Botwoon `-300f`, `R163` fast Draygon `-200f`, `R185–R195` Tourian `-300f`) yields **>3,000f (~50s) of structured, non-luck-dependent upside** from `~40:54` — comfortably clearing `40:22` without needing to pray for WR's Phantoon or Ridley luck.
