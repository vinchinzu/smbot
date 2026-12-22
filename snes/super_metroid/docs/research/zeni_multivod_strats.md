# ShinyZeni Multi-VOD Visual Strategy Analysis (Wave 4 Target Rooms)

Visual frame-by-frame inspection across ShinyZeni's 14 local Sub-41 PRKD VODs (`snes/super_metroid/refs/yt_reference/<vid>/video/<vid>.mp4`), cross-referenced against `snes/super_metroid/docs/research/zeni_ammo_ledger.csv`, `snes/super_metroid/docs/routes/PRKD_WR_ROOMS.csv`, and our `prkd_v13_pass4_rows` recordings.

Each target room was inspected across 3–5 contrasting VODs (fastest, 40:22 WR `NmMx9s-77Qo`, 40:36 2nd-best `dbDYK6db_uo`, and slowest outliers) via timestamped game-box contact sheets at 0.75–3.0 fps.

---

## Executive Summary & Misconceptions Cleared Up

1. **R202 Landing Site "+633f gap" is a pure measurement-boundary artifact — our bot is actually 7f FASTER than WR.**
   - `v4_row_202.npy` is **807f = 167f active movement + 640f trailing zero-input launch cutscene**.
   - `PRKD_WR_ROOMS.csv` row 202 (`wr_f = 174`) explicitly excludes the 640f launch cutscene (`807 - 174 = 633` phantom gap). Apples-to-apples, we are **167f vs 174f (`-7f`)**. Remove R202 from Wave 4 high-priority targets.
2. **Zeni runs a two-pause `0x1001` (Charge+Wave) ↔ `0x1007` (Charge+Ice+Wave+Spazer) beam lifecycle — ZERO pause menus in Maridia.**
   - He enters Ridley with **Wave-only (`0x1001`)** for **Wave SBA** (4 orbiting orbs, 1,200 dmg/PB), pauses **mid-Ridley** to re-equip **Ice+Spazer (`0x1007`)** for 300-dmg Charge shots, and then pauses **during Ridley's death explosion (0.00s RTA cost)** to unequip **Ice+Spazer back to `0x1001`**, keeping Wave SBA pre-armed through **both Botwoon (R158) and Draygon (R163)**.
3. **Ridley's 24-second spread (`60.78s` vs `84.99s`) is driven by whether early flight RNG lets him chain Wave SBAs #3–#5 (3,600 dmg).**
   - Fast kills spend **4–5 PBs** on Wave SBAs before pausing at `+22–24s`. Slow kills abort after PB #2 due to early high-flight/pogo RNG, pause early (`+17–20s`) with 3 PBs left unused, and eat a 45s pure Charge-beam grind + tail grabs.
4. **Draygon's fastest 42.88s (`BrtygvDbT_A`) is a 2-Swoop Blue-Suit kill (`9M + 2 PB`, 0 extra missiles after turrets).**
   - WR (`45.56s`, `14M + 1 PB`) needs 3 swoops because Swoop #1 spark stops short (`-25` vs `-57` dmg). Slowest (`56.66s`, `+13.8s`) combines Swoop #2 goop spit (extra real PB) + missed Swoop #3 kill + a **failed Blue-Suit exit jump** (`+7s`).
5. **Bat Cave (R100), Bubble Mountain (R095), and Red Fish (R173) spreads are mostly *intentional ammo/HP branching*, not RNG.**
   - **Bat Cave (4.64s vs 6.57s)**: Always entered with an active **blue-speed run** from R099 (not a stored spark). `4.64–4.90s` = **1 Gamet farm cycle** (when entry `S ≥ 4`); `6.20–6.57s` = **2 farm cycles** (`+1.7s`, when entry `S ≤ 3` or `M = 0`).
   - **Bubble Mountain (4.39s vs 6.99s WR vs 12.18s)**: `4.39–4.53s` **skips the left-door farm completely** and climbs straight up the right wall (`-2.5s` vs WR!). `12.18s` is a missed right-wall jump -> full fall to bottom.
   - **Red Fish (5.79s vs 6.92s WR vs 15.98s)**: `5.79s` skips farming; `6.71s` does 1 beam wave; `6.92s` drops 1 PB in tunnel; `15.98s` (`Brty`, entry `E=34, S=1`) intentionally farms 5 waves (`+180 E, +3 S`) for Tourian survival.

---

## 1. Botwoon (R158) & Draygon (R163) — Beam Config & Pattern Variance

### Beam Equipment Lifecycle (Verified Visually)

| Phase | Beam Bitmask | Equipped Beams | Where Switched | RTA Cost |
|---|---|---|---|---|
| Upper Norfair (through R104 Wave Beam) | `0x1007` | Charge + Ice + Wave + Spazer | Natural pickups | 0s |
| Lower Norfair Entry → Ridley Phase 1 | `0x1001` | **Charge + Wave ONLY** | Unequipped between R104 and R112 Main Hall | ~2s |
| Ridley Phase 2 (post-Wave SBAs) | `0x1007` | Charge + Ice + Wave + Spazer | Pause menu mid-Ridley (`+17s` to `+24s`) | ~2.5s |
| Ridley Death → Botwoon (R158) → Draygon (R163) | `0x1001` | **Charge + Wave ONLY** | Pause menu **during Ridley's death explosion** | **0.00s** |

- Confirmed visually via beam sprites (single purple Wave vs 3-pronged blue Ice+Wave+Spazer), pause-screen menu inspections inside Ridley (`dbDYK6db_uo`, `NmMx9s-77Qo`, `GigbkkRLxFM`, `k_YR4THHWxE`), and purple 4-orb Wave SBA casts in **all 14 VODs** on both Botwoon and Draygon.
- **No VOD pauses before Botwoon or Draygon.**

### Botwoon (R158) — 13.03s Fast vs 15.04s Slow

| VOD | RTA | Ammo Spent (M/S/PB) | Botwoon Pattern & Execution |
|---|---:|---|---|
| `BrtygvDbT_A` (fastest) | **13.03s** | `3M / 5S / 1PB` | Wave SBA at `+5.0s` (top-left). Botwoon emerges top-left and **dives vertically DOWN** → 5 Supers (`+7.7–9.2s`) + 3 Missiles (`+10.3–10.7s`) + SBA orbs. Dead at `+12.5s`. |
| `NmMx9s-77Qo` (WR) | **13.18s** | `3M / 5S / 1PB` | Identical Wave SBA (`+5.1s`) + vertical-dive pattern → `5S + 3M`. Dead at `+12.8s`. |
| `dbDYK6db_uo` (2nd best) | **14.26s** | `6M / 4S / 1PB` | Horizontal/away curve forces early switch to 6 Missiles (`+9.8–10.6s`). |
| `9tjlsUxt__E` (slowest) | **15.04s** | `6M / 4S / 1PB` | Wave SBA at `+5.0s`, but Botwoon emerges top-left and **swims HORIZONTALLY RIGHT** across the top (`+8.5–10.5s`) instead of diving down. Samus only lands **4 Supers** before Botwoon curves to the far-right wall and dives late, requiring **6 Missiles** (`+10.3–11.2s`) → `+2.0s`. |

- **Actionable takeaway**: Botwoon R158 requires `0x1001` (Charge+Wave) pre-equipped from Ridley's death so the opening `+5.0s` **Wave SBA** pre-damages Botwoon's head on emergence. The 13.0–13.4s cluster (8/14 VODs) is the vertical-dive RNG (`5S + 3M`); the 14.3–15.0s tail is horizontal-right RNG (`4S + 6M`, `+1.2–2.0s`).

### Draygon (R163) — 42.88s Fast vs 45.56s WR vs 56.66s Slow

All 14 VODs open identically (`+0–30s`): destroy 3 turrets (`9M`, or `6M+1S`), wait on the left, cast **Wave SBA #1 at `+22.4s`**, short-charge on the floor (`+27–29s`), and **Shinespark #1** into Draygon during Swoop #1 (`+29.5s`) while Wave SBA orbs connect simultaneously.

| VOD | RTA | Ammo Spent (M/S/PB) | Damage | Swoop Count & What Happened |
|---|---:|---|---:|---|
| `BrtygvDbT_A` (fastest) | **42.88s** | `9M / 0S / 2PB` | 131 | **2-Swoop Blue-Suit kill!** Deep Swoop #1 spark (`-57`). Swoop #2 is a **clean swoop (no goop)** → Wave SBA #2 (`32.8s`) + floor short-charge → **Shinespark #2 (`+34.7s`) triggers Blue Suit & kills Draygon on Swoop #2 (`+35.7s`)** with **0 extra missiles**. Instant Blue-Suit vertical spark exit. |
| `NmMx9s-77Qo` (WR) | **45.56s** | `14M / 0S / 1PB` | 93 | **3-Swoop kill (`+2.7s`).** Swoop #1 spark ends earlier (`-25` vs `-57`), Swoop #2 comes high → fires **5 Missiles (`+33.5–34.1s`)** instead of sparking → kills with **Shinespark #2 + Blue Suit on Swoop #3 (`+38.3s`)**. |
| `dbDYK6db_uo` (2nd best) | **45.92s** | `9M / 0S / 3PB` | 117 | **Goop-spit adaptation (`+3.0s`).** Deep Swoop #1 spark (`-57`), Wave SBA #2 (`32.7s`), then Draygon **spits goop** on Swoop #2 → Zeni drops a **real Power Bomb (`33.5s`)** to clear goop & deal damage, short-charges through the PB flash, and lands Swoop #3 Blue-Suit kill (`+37.5s`). |
| `2YkZrf-i4zU` (slowest) | **56.66s** | `13M / 0S / 3PB` | 93 | **Double disaster (`+13.8s`).** (1) Swoop #2 goop spit (`33.4s` real PB) + missed Swoop #3 kill → forced **Swoop #4 + 4 Missiles (`+40.0–42.5s`, +6.5s)**; (2) **missed the Blue-Suit exit climb (`+45–53s`)**, fell back into the pit, and spent `+7s` re-climbing + collecting drops. |

- **Actionable takeaway**: The gold-standard deterministic strat for our bot is `BrtygvDbT_A`'s **Wave SBA #1 + deep Swoop #1 spark (`-57`) + Wave SBA #2 + Swoop #2 Blue-Suit spark kill** (`42.88s`, 9M + 2 PB, zero post-turret missiles), with `dbDYK6db_uo`'s real-PB goop clear as the Swoop #2 goop-spit fallback (`~45.9s`).

---

## 2. Ridley (R122) — 60.78s Fast vs 63.83s WR vs 84.99s Slow

| VOD | RTA | Ammo Spent (M/S/PB) | Damage | Pause #1 Time | Why Fast vs Slow |
|---|---:|---|---:|---:|---|
| `dbDYK6db_uo` (fastest) | **60.78s** | `18M / 10S / 5PB` | 110 | `+22.7s` | Chains **ALL 5 Wave SBAs** (`4.9, 11.7, 14.4, 17.7, 20.8s` = up to **6,000 dmg**!) + 12 intro Missiles + 3 interleaved Supers before pausing to equip `0x1007`. Remaining `6M + 7S` + brief Charge shots finish Ridley at `+52s`. |
| `oae_m30-cfI` (2nd fast) | **61.28s** | `15M / 10S / 5PB` | 80 | ~`+23s` | Same **5 Wave SBA** chain (`4.9, 11.6, 14.3, 17.5, 22.1s`), 10 intro Missiles + 3 interleaved Supers → quick post-pause finish. |
| `NmMx9s-77Qo` (WR) | **63.83s** | `18M / 10S / 4PB` | 95 | `+20.0s` | Entered with **4 PBs** → **4 Wave SBAs** (`5.0, 11.6, 14.3, 17.6s`, 1,200 less SBA dmg than 5 PB) → pauses at `+20s` → needs ~3s more Charge+Ice+Wave+Spazer shots. |
| `k_YR4THHWxE` (2nd slow) | **77.14s** | `20M / 7S / 2PB` | 170 | `+18.7s` | Early high-flight/swoop RNG after SBA #2 (`11.6s`) → **aborts SBAs #3–#5 (3 PBs unused!)**, dumps `10M + 7S` early, pauses at `+18.7s`, then endures a **48s Charge-beam fight** with **2 tail grabs (`+30.7s`, `+61.3s`)** + low entry Supers (`S=7`). |
| `GigbkkRLxFM` (slowest) | **84.99s** | `20M / 9S / 2PB` | 210 | `+17.3s` | Early swoop/pogo RNG after SBA #2 (`11.6s`) → **aborts SBAs #3–#5 (3 PBs unused!)**, pauses early (`+17.3s`), dumps `9M + 9S` (`+22–28s`), then suffers a **45s pure Charge-beam slog (`+28–73s`)** with repeated high ceiling hovers + **2 tail grabs (`+50.7s`, `+64.0s`)**. |

- **Universal Death-Pause Trick (all 14 VODs)**: During Ridley's death explosion (`+56s` `dbDY`, `+60s` `NmMx`, `+72s` `k_YR`, `+78s` `Gigb`), Zeni pauses to **unequip Ice + Spazer (`0x1007` → `0x1001`)** at **0.00s RTA cost**.
- **Actionable takeaway**: Entering Ridley with **5 PBs and `0x1001`** and chaining **all 5 Wave SBAs** (`4.9s..21s`) before equipping `0x1007` is worth **+15–24 seconds** over a 2-PB fight (`3 × 1,200 = 3,600` dmg = 12 full Charge shots saved).

---

## 3. Bat Cave (R100) + Speed Booster Hall (R099) — 4.64s Fast vs 6.57s Slow

- **R099 → R100 Entry (identical across fast & slow)**: Zeni NEVER uses a stored shinespark here. He runs left through R099 (`5.40–5.81s`) in **active blue-speed Speed Booster**, shoots the left door open while blue-running, and **carries active blue speed through the door into Bat Cave**, instantly killing the first emerging Gamet (`+7.6s`). (In WR `NmMx9s-77Qo`, he lost blue speed on entry and shot 1 Missile at the first Gamet.)
- **Why R100 is strictly bimodal (`4.64–4.90s` vs `6.20–6.57s`)**: **1 Gamet farm cycle vs 2 Gamet farm cycles**, driven by entry ammo!

| Tier | VODs (examples) | RTA | Entry `M / S` | Exit `M / S` | Visual Mechanism |
|---|---|---:|---|---|---|
| **1-Cycle Fast** (7/14 VODs) | `0sm2rKllXGg`, `k_YR4THHWxE`, `GigbkkRLxFM` | **4.64–4.90s** | `M=0..10, S=4..8` | `M=10..15, S=5..10` | Blue-speed kills wave 1a on entry → brief morph/hop resets pipe + 1 Ice+Wave+Spazer shot kills wave 1b → jumps straight left over the wall (`-2` lava tick). |
| **2-Cycle Slow** (6/14 VODs) | `dbDYK6db_uo` (6.36s), `NmMx9s-77Qo` (6.57s), `2YkZrf-i4zU` (6.31s) | **6.20–6.57s** | **`S=2..3`** (or `M=0`) | `M=12..15, S=6..10` | Low Supers on entry (`S=2` in both `dbDY` and `NmMx`) → deliberately stays **+1.7s** at the pipe to kill a **2nd Gamet wave** before exiting! |

- **Actionable takeaway**: Ensure entry into Bat Cave with `S ≥ 4` (or `M ≥ 4, S ≥ 4`) and **carry active blue speed from R099** to execute the **1-cycle 4.64s Bat Cave** (`-1.93s` faster than WR's 6.57s!).

---

## 4. Attic (R058) & Crateria Kihunter Return (R066)

### Attic (R058) — 9.09s Fast vs 9.67s WR vs 13.88s Slow

All 14 VODs drop 1 Power Bomb immediately on entry (`+2.2s`) to wipe the first two Ki-Hunters + 1 Missile (`+3.0s`). **Zeni NEVER waits for drops in Attic.**

| VOD | RTA | Spent (M/S/PB) | Damage | Cause of Time Spread |
|---|---:|---|---:|---|
| `2YkZrf-i4zU` (fastest) | **9.09s** | `2M / 3S / 1PB` | 0 | Clean entry PB + uses **1 Super + 1 Missile** (`+8.9s, +9.3s`) to insta-kill the exit Ki-Hunter at the left door! (Same `1S+1M` finish in top 5 runs: `9.09–9.30s`.) |
| `NmMx9s-77Qo` (WR) | **9.67s** | `8M / 2S / 1PB` | 0 | Clean entry PB, but conserves a Super by shooting **4 Missiles (`+9.5, 10.1, 10.3, 10.6s`)** at the exit Ki-Hunter (`+0.58s`). |
| `mfv4I90ZWL4` (slowest) | **13.88s** | `7M / 3S / 1PB` | 80 | **Double execution fail (`+4.8s`)**: (1) entry PB missed a Ki-Hunter → `-20` hit at `+5.8s` (`+1.5s`); (2) missed shots on exit Ki-Hunter → `-60` knockback hit at `+12.4s`, ran dry on Missiles (`6→0`), forced to switch to a Super (`+3.3s`). |

### Crateria Kihunter Return (R066) — 5.29s Fast vs 7.35s Slow

The bottom floor hatch is an **unlocked blue door** (needs 1 beam shot on the way down).

| VOD | RTA | Spent / Got | Damage | Visual Mechanism |
|---|---:|---|---:|---|
| `dbDYK6db_uo` (fastest) | **5.29s** | `0 / +1PB` | 0 | Clean spin-jump over upper Ki-Hunter → **1-pass Pseudo-Screw kill** on left-ledge Sidehopper (`+6.33s`) → catches PB drop mid-fall → **shoots DOWN while falling (`+7.33s`)** so the blue hatch is already open before landing! (10/14 VODs are `5.29–5.56s`.) |
| `-0Z5D8DJmOg` (slow) | **6.42s** | `0 / +1PB` | 0 | Missed 1-pass Sidehopper kill (needed 2nd pass at `+7.0s`) AND didn't shoot the blue hatch until landing on top of it (`+8.33s`, `+1.1s`). |
| `2YkZrf-i4zU` (slowest) | **7.35s** | `0 / +1PB` | 5 | Clipped by upper Ki-Hunter (`-5` at `+3.0s`) + missed Sidehopper 1-pass kill → landed, fired 2nd Charge shot (`+7.33s`), waited for PB drop (`+8.0s`, `+2.1s`). |
| `mfv4I90ZWL4` (low-HP adapt) | `~7s` | **`1S` / `+1PB, +20E`** | 0 | Entered with **`E=34, PB=0`**! After Sidehopper #1 drops PB (`0→1`), **deliberately fires 1 Super (`S 7→6`) at Sidehopper #2** to farm a `+20` Big Energy drop (`E 34→54`) before leaving! |

---

## 5. High-Variance Navigation Rooms

### Bubble Mountain (R095, ±7.8s: 4.39s to 12.18s)

- **Fast No-Farm (`-ip4LDwDpeo` 4.39s, `k_YR4THHWxE` 4.53s — 2.5s FASTER than WR!)**: Enters with healthy ammo (`M=7..14, S=6..7`), **completely skips the left-door enemy farm**, wall-jumps straight up the right wall, takes 1 intentional `-2` damage boost off the top red enemy (`+5.33s`), shoots the green door with 1 Super, and exits in **4.4–4.5s**.
- **Standard Farm (`NmMx9s-77Qo` WR 6.99s + 9 other VODs at `6.74–8.12s`)**: Enters lower on Supers/Missiles → **intentionally detours down-left (`+3.2–4.4s`)** to kill/farm enemies near the left door + top ledge (`+2.4s`).
- **Slow Outlier (`BrtygvDbT_A` 12.18s, +7.8s)**: Attempted the fast right-side climb, **missed a wall-jump at `+5.5s`**, fell all the way to the bottom floor (`+7.5s`), froze a Ripper (`+8.5s`), and re-climbed from scratch (`+7.6s` pure execution miss).

### Wasteland Return (R126, ±3.6s: 11.95s to 15.54s)

- **Clean Baseline (`BrtygvDbT_A` 11.95s, `NmMx9s-77Qo` 12.18s, 9/14 VODs at `11.95–12.31s`)**: Climb shaft → drop PB at `+5.8s` to blow ceiling → immediately wall-jump out (`+8.8s`) → deliberate single `-40` Ki-Hunter/Desgeega damage boost in the hallway → build Speed Booster onto the crumble bridge (`-7` spike tick on exit).
- **Double-Hit (`dbDYK6db_uo` 13.54s, +1.6s)**: Ate a **2nd `-40` knockback hit (`+11.6s`)** in the Ki-Hunter hallway, delaying Speed Booster charge.
- **Shaft + Exit Bonk (`kAtr9cPRWQ4` 15.54s, +3.6s)**: Missed the wall-jump / unmorph timing at the shaft lip right after the PB (`+8.5–10.5s`, `+1.8s`) AND lost blue speed at the far-right crumble blocks (`+15.5–17.0s`, `+1.8s`).

### Three Musketeers (R130, ±3.1s: 9.30s to 12.41s)

- **Fast Intentional `-50` Damage Boost (`GigbkkRLxFM` 9.30s, `oae_m30-cfI` 9.30s, 8/14 VODs at `9.30–9.52s`)**: Runs straight through the tight maze and eats **1 controlled `-50` red Ki-Hunter hit (`+8.4s`)** with leftward momentum straight into the exit corridor!
- **Safe No-Hit Dodge (`ImFCWj415j4` 10.67s, `-0Z5D8DJmOg` 10.70s, `k_YR4THHWxE` 11.35s — `dmg = 6–7` only!)**: Entered lower on HP (`E=81–104`) → **deliberately pauses/dodges around the red Ki-Hunter (`+8.4–10.0s`)** to avoid `-50` damage, costing **`+1.4–2.0s`**.
- **Knockback Pinball (`NmMx9s-77Qo` WR 11.58s, `dbDYK6db_uo` 12.13s, `BrtygvDbT_A` 12.41s)**: Got **knocked BACKWARD (right/down)** into the maze corridors! WR `NmMx` ate **TWO `-50` hits (`8.7s` and `10.3s`, `-106` total)** and bounced back down a level (`+2.3s`); `Brty` got cornered on the second maze turn (`+3.1s`).

### Red Fish (R173, ±10.2s: 5.79s to 15.98s)

Four clean resource-driven tiers right before Tourian/Mother Brain:

| Tier | VODs | RTA | Entry `E / S` | Got `E / S` | Mechanism |
|---|---|---:|---|---|---|
| **1. Zero-Farm Skip** | `GigbkkRLxFM` | **5.79s** | `139 / 3` | `0 / 0` | Drops out of morph tunnel and **walks straight out the left door** without touching the enemy spawner (`-1.1s` vs WR). |
| **2. No-PB Beam Farm** | `2YkZrf-i4zU`, `k_YR4THHWxE`, `-ip4LDwDpeo` | **6.71–6.77s** | `69–196 / 3–5` | `+20..40 / +1..2` | Kills 1 wave at the spawner with Wave Beam (`0 PB`, `0 dmg`), grabs drops, exits. |
| **3. 1-PB Tunnel Farm** (standard) | `NmMx9s-77Qo` WR (6.92s) + 8 VODs | **6.89–7.07s** | `34–129 / 2–8` | `+20..60 / +0..3` | Drops **1 PB inside the upper morph tunnel (`+5.6–5.9s`)**; blast wipes all 3 spawned enemies right as Samus drops onto the hole (`-5` contact tick). |
| **4. Emergency Multi-Wave Farm** | `BrtygvDbT_A` | **15.98s** | **`34 / 1`** | **`+180 / +3`** | Entered nearly dead with 1 Super → did the PB wave, then **intentionally stayed for 4 more beam waves (`+9.0–16.5s`)** to reach `E=209, S=4` for Tourian! |

---

## 6. Landing Site Escape (R202) — Resolving the Phantom "+633f Gap"

### Frame Accounting (`v4_row_202.npy` vs `PRKD_WR_ROOMS.csv`)

- **`v4_row_202.npy` (`prkd_v13_pass4_rows`)**:
  - Total frames: **807f**
  - Active inputs (`frame 0` → `frame 166`, final `DOWN` boarding press): **167f (2.78s)**
  - Trailing zero-input frames (`frame 167` → `frame 806`, fixed gunship launch cutscene until `ENDING_OR_CREDITS` in `combat/escape.py:play_ship_launch_searched`): **640f (10.67s)**
- **`PRKD_WR_ROOMS.csv` row 202**:
  - `wr_f = 174` (2.90s), `v8_f = 224`, `v8_ledger_f = 864` (`864 - 224 = 640f`).
  - Column `review` explicitly states: `"Compare the blue hop and landing at the first forward pose. Exclude 640f of launch."`
- **Verdict**: The apparent `+633f` gap (`807 - 174`) is **100% the 640-frame ship launch cutscene**. Apples-to-apples active movement is **167f (ours) vs 174f (WR) → our bot is ALREADY `-7f` (`-0.12s`) FASTER than WR.**

### Visual Verification Across Zeni's R202 VODs

Zeni's AutoSplitter `rta_s` (`13.19–14.91s` = `791–895f`) **includes** the 640f launch cutscene (until fade-out to ending). Subtracting 640f (10.67s):

| VOD | Full `rta_s` | Active Move (`rta - 10.67s`) | Visual Execution |
|---|---:|---:|---|
| `mfv4I90ZWL4` (fastest) | **13.19s** | **~2.52s (~151f)** | Immediate **blue-speed run** from west door → high-speed **blue-hop onto gunship deck** → instant `DOWN` board. |
| `NmMx9s-77Qo` (WR) | **13.54s** | **~2.87s (~172–174f)** | Same blue-speed run + blue-hop onto gunship, slightly slower brake/alignment on deck. |
| `kAtr9cPRWQ4` (slowest) | **14.91s** | **~4.24s (~255f)** | **Failed to get Speed Booster charge** (normal pink run the entire way across the hills) → loses `~1.4–1.7s`. |

- **Actionable takeaway**: Do **not** spend Wave 4 optimization budget chasing a nonexistent 633f in R202. At `167f` active movement, our `play_ship_launch_searched` is already faster than WR (`174f`), with at most ~10–15f of theoretical ceiling (`~151f` in `mfv4I90ZWL4`).

---

## 28-VOD Expansion Addendum (3 New Gold Records)

Visual inspection of the 3 standout record clips discovered after expanding the local corpus from 14 → 28 ShinyZeni VODs:

### 1. `R122` Ridley — `kt4jb4tWI8o` (`57.11s`, `-3.67s` vs prior min `60.78s`, `-6.72s` vs WR `63.83s`)
- **Identical two-pause `0x1001` ↔ `0x1007` architecture**: Enters with `0x1001` (Charge+Wave, `E=243, M=20, S=10, PB=5`), chains **all 5 Wave SBAs** (`4.9, 11.6, 14.2, 17.5, 20.6s`) + `10M` intro + `3S` interleaved, pauses at `+22.7–25.3s` to equip `0x1007` (Ice+Spazer), and pauses for free during Ridley's death explosion (`+52.0–53.3s`) to unequip back to `0x1001`.
- **Where the `-3.67s` over `dbDYK6db_uo` (`60.78s`) comes from**:
  1. **Zero ceiling-hover / pogo stalls after pause**: Immediately lands overhead Charge shot (`+28.0s`), then Ridley drops straight to mid-floor at `+33.1–36.6s`, letting Zeni dump **all 8 remaining Missiles + all 7 remaining Supers uninterrupted in 3.5s** (`18M + 10S + 5PB` total, zero misses).
  2. **11-second Charge finish (`+36.6s → +48.0s` death explosion)**: Ridley stays low/mid on every cycle (no high ceiling hovers, 0 grabs, only one `-40` contact hit at `45.0s`), starting his death animation at **`+48.0s`** vs `dbDY`'s **`+52.0s`** (`-4.0s`).
- **Actionable takeaway**: Confirms `5 Wave SBAs (0x1001) → pause to 0x1007 → uninterrupted M+S dump → low-cycle Charge finish` has a human floor of **`57.11s`** (`~3,427f`) — and a bot with deterministic RNG manipulation / optimal Shot+SBA overlap can target **sub-57s**.

### 2. `R163` Draygon — `LtkdQ0GGi-M` (`41.96s`, `-0.92s` vs `BrtygvDbT_A` `42.88s`, `-3.60s` vs WR `45.56s`)
- **Same 2-Swoop Blue-Suit kill (`9M / 0S / 2PB`, zero post-turret missiles)** as `BrtygvDbT_A`, shaved by **`-0.92s`** via two cleaner transitions:
  1. **Slightly faster turret clear + tighter Swoop #2 Blue-Suit kill**: Finishes turrets `0.3s` earlier (`8.5s` vs `8.8s`), takes the same deep Swoop #1 spark (`29.5s: -57`), casts Wave SBA #2 (`32.7s`), and triggers Blue Suit cleanly on Swoop #2 with a **shorter spark/contact (`34.1s: -26` dmg vs `Brty`'s `-64`, saving 38 HP!)**; Draygon explodes at **`+35.7s`**.
  2. **Zero-delay Blue-Suit exit**: Runs **through Draygon's exploding corpse (`+36.3–37.0s`)** with Blue Suit active and fires an **immediate vertical shinespark (`+37.7–38.0s`)** straight to the upper-left exit door (final exit ticks `38.6s / 40.1s` vs `Brty`'s `38.2s / 40.6s / 42.1s`).
- **Actionable takeaway**: **`41.96s` (`~2,518f`)** is the new gold Draygon target — `9M + 2PB`, 2-swoop Blue-Suit kill, and running through Draygon's death explosion straight into the vertical exit spark.

### 3. `R100` Bat Cave — `Xuwvx3DljqA` (`3.49s`, `-1.15s` vs `0sm2rKllXGg` `4.64s`, `-3.08s` vs WR `6.57s`)
- **0-Cycle Straight-Through Run (ZERO pipe wait!)**: Enters from R099 (`5.72s`) carrying **active blue-speed Speed Booster** with healthy ammo (**`E=299, M=7, S=7, PB=3`**).
- Active blue speed **instant-kills the first Gamet emerging from the pipe (`+7.6s`)**; Zeni **never morphs and never pauses for a second spawn** — he jumps straight left over the wall, scooping `+8M` (`M: 7 → 15` FULL!) on the fly (`4.6s`), drops down the shaft (`-2` lava tick at `5.5s`), and exits in **`3.49s`** (`E=297, M=15, S=7, PB=3`).
- **Completes the 3-tier Bat Cave model**:
  - **0-Cycle Straight-Through (`3.49s`, `Xuwvx3DljqA`)**: Entry `M ≥ 7, S ≥ 7` → blue-speed entry kill + scoop drops in stride, zero wait (`-3.08s` vs WR!).
  - **1-Cycle Pipe Farm (`4.64–4.90s`, `0sm2`, `Gigb`)**: Entry `S = 4–6` → wait for 1 pipe respawn (`+1.15s`).
  - **2-Cycle Pipe Farm (`6.20–6.57s`, `dbDY`, WR `NmMx`)**: Entry `S = 2–3` or `M = 0` → wait for 2 pipe respawns (`+2.7–3.1s`).
