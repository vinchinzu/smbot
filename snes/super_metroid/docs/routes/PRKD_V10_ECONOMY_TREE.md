# PRKD v10 Resource Economy, Damage Audit & Decision Tree

**Baseline:** Audited PRKD v9 pass 1 (`prkd_v9_pass1_clean`) — **42:02.85 matched** (`151,371f`, WR `+6,290f` / `+104.83s`), **42:13.52 ledger** (`152,011f`).  
**Target (v10):** **Sub-41:00 matched** (`≤147,599f`, need **`-3,772f` / `-62.87s`** from v9 pass 1).  
**Companion docs:** [PRKD_SUB_WR_PLAN.md](PRKD_SUB_WR_PLAN.md) · [PRKD_WR_ROOMS.csv](PRKD_WR_ROOMS.csv) · [plan.md](../plan.md) · [RNG.md](../RNG.md)

---

## 1. Core Thesis: Why Local Room Min-Maxing Cost Us 2,000+ Frames

Across the entire 42-minute run, v9 and WR take **nearly the exact same total damage** (`-1,413 HP` in v9 vs `-1,440 HP` in WR) — **we just take it in the wrong rooms**, and we skip cheap on-the-way enemy kills/drops that WR uses to stay stocked.

Every time a room controller min-maxed local frames by tanking damage or skipping a quick enemy kill, a downstream **threshold gate** tripped and forced a slow safe line, a boss slowdown, or a dedicated farm room:

| Local "Win" (Where v9 over-min-maxed) | Local Gain | Resource Lost vs WR | Downstream Cascade Triggered | Downstream Cost |
|---|---:|---|---|---:|
| **R31 Green Pirates Shaft** (TAS damage boost x3) | `-60f` | **`-60 HP`** (139 vs 199) | Drops below Alpha PB / Phantoon healthy floor | Part of Cascade A |
| **R39 Green Hill Zone** (ran through 2 Geemers + Sidehopper) | `-105f` | **`-40 HP, -2 M`** (89/5 vs 189/9) | **Cascade A:** R44 forced safe line (`+188f`), R52 3M+1PB eye (`+213f`), R53 low-HP/low-ammo Phantoon (`+310f`), R66 Kihunter HP farm (`+202f`), R95/96/100 M=0 Norfair tax (`+401f`) | **`+1,314f`+** |
| **R45 Caterpillar / R35 Early Supers / R60 / R83 / R86** (skipped on-the-way kills/drops) | `~-20f` | **`-2 S` (R45), `-12 M` (by R92)** | Can't Super R52 eye without starving R96 Bat Cave (`p3s` proved `+702f` penalty at `M0`!) | **`+500f`+** |
| **R113 Fast Pillars** (p2/p3 fast entry takes 50 HP hit) & **R115 Worst Room** (`-50 HP`) | `-33f` (p2) | **`-50 HP` (R115) & `-1 PB` (R109/113)** | **Cascade C:** R117 can't run 2-PB fast line (`+359f`), R118 enters E64 PB1 vs E124 PB2 (`+332f`), R122 Ridley enters `E161 S7 PB0` (`+189f`) | **`+880f`+** |
| **R163 Draygon** (spends 2 Supers instead of Missiles; exits `S1` vs WR `S3`) & **R172 Mt. Everest** (`-30 HP` spark) | `0f` | **`-2 S` (Draygon), `-30 HP` (R172)** | **Cascade D:** Forces R173 Red Fish pipe refill (`+172f`) to meet R178 Gunship Skip (`E>=65, S>=3`) + R172 slow line (`+185f`) | **`+357f`+** |

**Rule for v10:** Never evaluate a room in isolation. Every room has a **Resource Exit Contract** (`E / M / S / PB`) priced against the next **Gate Room** (see Decision Tree below). Taking `+30..60f` to kill an enemy, dodge 50 HP of damage, or use RNG-lookahead (via save/restore shot-frame / kill-frame fuzzing, zero RAM writes) to lock a `+20 HP` / `+2 M` / `+2 S` / `+1 PB` drop is a **massive net win** whenever it unlocks a `-180f` to `-500f` gate downstream.

---

## 2. Complete Damage Audit (v9 vs WR)

### A. Where v9 Takes Unnecessary Damage (Fix These!)

| Row | Room | v9 dE | WR dE | v9 Gap | Root Cause & v10 Fix |
|---:|---|---:|---:|---:|---|
| **R031** | Green Pirates Shaft | **`-60`** | **`0`** | `-60f` | Followed 4010M TAS which took 3x20 pirate hits (f73/178/285). Replace with reactive 0-dmg descent (beam/dodge or 1-missile kill + drop lookahead). |
| **R039** | Green Hill Zone | **`-40`** | **`+10`** | `-105f` | Took 10+10 from two 10-HP Geemers (f97/208) and 20 from Sidehopper (f416). Shoot/kill on the run with drop-lookahead for `+2M / +HP`. |
| **R094** | Rising Tide | **`-24`** | **`-5`** | `+67f` | Lava/enemy touches during climb; clean beam climb saves both time and ~20 HP. |
| **R113** | Fast Pillars (p2/p3) | **`-50`** (p2/p3) | **`0`** | `+71f` | Faster R112 pose-9 arrival bounces at f95 into lava/hit; search prep timing with `no_damage=True`. |
| **R115** | Worst Room | **`-50`** | **`0`** | `+112f` | Ninja pirate contact during climb. Search clean dodge/kill climb so R116–R118 enter at `E>=105`. |
| **R120** | Plowerhouse | **`-69`** | **`-30`** | `+46f` | Extra enemy contact before Ridley; tighter sprint enters Ridley `E>=195`. |
| **R172** | Mt. Everest return | **`-30`** | **`0`** | `+185f` | Diagonal spark loses 30 HP (`73→43`) and takes `659f` vs WR `474f` (`66→66`). Use clean crab hspark / direct climb. |

### B. Where WR Intentionally Spends HP to Buy Big Speed (Unlock These!)

| Row | Room | WR dE | v9 dE | Speed Bought by WR | HP Gate Required to Unlock |
|---:|---|---:|---:|---:|---|
| **R044** | Alpha Power Bomb | `-20` | `0` | **`-188f`** (already coded: `-197f`!) | Enter `E>=110` so Phantoon still enters `E>=90` (never `<50`). |
| **R056** | WS West Super | `-30` | `0` | **`-41f`** | Enter `E>=150` from healthy Phantoon exit. |
| **R066** | Crateria Kihunter ret | `0` (E50) | `+20` (farm) | **`-202f`** | Enter `E>=45` (requires `E>=170` into R62 Bowling `-120`). |
| **R118** | Wasteland | `-57` | `0` | **`-332f`** | Enter `E>=105, PB>=2` (requires R115 `0` dmg + R109/113 PB). |
| **R130** | Three Musketeers ret | `-106` | `-79` | **`-144f`** | Enter `E>=155` (via Ridley drops + R123 farming pickup). |
| **R163** | Draygon | `-93` | `-69` | **`-369f`** | Enter `E>=255, M>=15, S>=3`; exit `E>=175, S>=3`. |

---

## 3. PRKD v10 Resource Economy & Decision Tree

```mermaid
flowchart TD
    R30["R30 Terminator<br/>E199 M5 S0 PB0"] --> R31["R31 Green Pirates<br/>DECISION: 0-dmg descent<br/>(+20..40f) vs TAS -60HP"]
    R31 -->|"E>=189 M5"| R35["R34-35 Early Supers<br/>+2M drop lookahead?<br/>Target: E>=179 M2 S5"]
    R35 --> R39["R39 Green Hill Zone<br/>DECISION: Kill Geemers/Hopper<br/>(+40..70f) -> +40HP, +2..4M"]
    R39 -->|"E>=145 M7..9 S3"| R44["R44 Alpha PB GATE<br/>E>=110 -> Fast -20HP line (-197f)<br/>Exit: E>=125 M7..9 S3 PB5"]
    R44 --> R45["R45 Caterpillar<br/>DECISION: Cacatac Super drop<br/>(+2S, ~+50f) unlocks R52 Super-eye"]
    R45 -->|"S>=4 & M>=10 into R52"| R52["R52 Basement GATE<br/>S>=2 -> 1-Super eye (-213f)<br/>+ 60f R1 Phantoon roll"]
    R45 -->|"S=3 fallback"| R52M["R52 Missile/PB eye<br/>(771f, costs +213f)"]
    R52 --> R53["R53 Phantoon GATE<br/>Entry E>=120 M>=10 S>=2<br/>Target Kill <2800f<br/>Exit Contract: E>=180 M>=10 S>=4 PB>=3"]
    R52M --> R53

    R53 --> R58["R58 Attic + R59-63 Gravity<br/>Fast PB Attic (-200f) if PB>=3<br/>Enter Bowling R62 E>=170"]
    R58 -->|"Exit Bowling E>=50"| R66["R66 Kihunter Return GATE<br/>E>=45 -> Direct cross (-202f)<br/>No HP farm!"]
    R58 -->|"Exit Bowling E<45"| R66F["R66 Slow Farm (+202f)"]

    R66 --> R79["R79-82 Hi-Jump Loop<br/>R80 outbound E-Tank + R82 Sova-tracked PB<br/>Saves ~250f; M>=6 avoids R83 Super burn"]
    R79 --> R92["R83-95 Ice -> Bubble Mtn<br/>M>=10 -> Use Missiles on red doors<br/>Keep S>=2 PB>=3 into Bat Cave"]
    R92 -->|"S>=1 or M>=5"| R96["R96 Bat Cave + R100 Stock<br/>Fast R96 (380f) + fast R100<br/>Exit R100: E297 M>=10 S>=8 PB>=3"]
    R92 -->|"M0 S0 dry"| R96F["R96 Shelf Farm (+520f FAIL)"]

    R96 --> R109["R109 Kronic + R113 Fast Pillars<br/>R109 PB drop -> PB4<br/>R113 0-dmg fix -> E182 PB5"]
    R109 --> R115["R115 Worst Room GATE<br/>0-dmg climb -> E>=105 PB>=4"]
    R115 -->|"E>=105 PB>=4"| R117["R117-118 LN Gauntlet<br/>R117 2-PB fast (-359f)<br/>R118 damage shaft (-332f)"]
    R115 -->|"E<90 or PB<=3"| R117S["R117-118 Safe lines (+690f FAIL)"]

    R117 --> R122["R122 Ridley + R123-132 Escape<br/>Enter E>=185 S>=9<br/>R126-127 fast climb (-400f)<br/>R130 dmg boost if E>=155 (-144f)"]
    R122 --> R146["R142-157 Kraid -> Botwoon Hall<br/>Keep R146 S10; R158 enters S>=8 M>=10"]
    R146 --> R158["R158 Botwoon + R163 Draygon<br/>Botwoon fast kill (<1100f) + M/E drops<br/>Draygon uses M (keeps S>=3, E>=175, BS=1)"]
    R158 -->|"Exit R165 E>=65 S>=3"| R172["R172 Everest 0-dmg + R173 Direct<br/>Skip Red Fish pipe (-172f)<br/>R172 475f (-185f)"]
    R158 -->|"Exit R165 E<60 or S<3"| R173P["R173 Red Fish Pipe (+172f)"]
    R172 --> R178["R178 Gunship Skip GATE<br/>Needs E>=65 & (S>=3 or S>=2,M>=5)<br/>Direct sprint 460f (vs 1515f refill)"]
    R178 --> R185["R185-202 Tourian & Escape<br/>Protect -467f WR lead; tune R182 & R191"]
```

---

## 4. Exact Resource Checkpoint Contracts (v10 Targets)

Every segment chain is **rejected** if it breaks the next gate's minimum contract without proving a strictly faster sum through the downstream gate:

| Checkpoint | After Row | v9 Actual (E/M/S/PB) | WR Actual | **v10 Contract (Target)** | Why This Threshold Matters |
|---|---:|---|---|---|---|
| Green Elevator | R33 | `139 / 5 / 0 / 0` | `199 / 2 / 0 / 0` | **`E>=185, M>=5`** | Preserves 5M for R34 pink door while keeping full HP for Brinstar/Alpha. |
| Noob Bridge exit | R40 | `89 / 5 / 4 / 0` | `189 / 9 / 4 / 0` | **`E>=155, M>=7, S>=4`** | Survives R42 Hellway (`-32`) + R44 fast line (`-20`) with `E>=100` for WS. |
| Alpha PB exit | R44 | `57 / 5 / 3 / 5` | `137 / 9 / 3 / 5` | **`E>=115, M>=7, S>=3, PB=5`** | Enables R44 `-197f` without tripping Phantoon `low_entry_hp` (`E<50`). |
| Phantoon entry | R52 | `57 / 7 / 1 / 1` | `152 / 13 / 2 / 1` | **`E>=115, M>=11, S>=2, PB>=1`** | Enables R52 Super-eye (`-213f`) + aggressive Phantoon fight (`-250f`). |
| Phantoon exit | R53 | `102 / 4 / 5 / 5` | `192 / 12 / 1 / 4` | **`E>=175, M>=10, S>=4, PB>=3`** | Survives R62 Bowling (`-120`) at `E>=50` → skips R66 farm (`-202f`); feeds Norfair. |
| Gravity exit | R63 | `22 / 3 / 6 / 4` | `52 / 7 / 4 / 2` | **`E>=48, M>=8, S>=4, PB>=2`** | Direct R66 Kihunter crossing (`479f` vs `681f`). |
| Bat Cave exit | R100 | `297 / 2 / 8 / 3` | `297 / 15 / 8 / 3` | **`E>=290, M>=8, S>=8, PB>=3`** | Feeds Wave + Lower Norfair without R96/R100 slow shelf farms. |
| Fast Pillars exit | R113 | `182 / 2 / 6 / 4` | `179 / 20 / 6 / 5` | **`E>=180, S>=6, PB>=5`** | Zero-damage R113 + extra PB from R109/113 unlocks R117 2-PB descent. |
| Worst Room exit | R115 | `64 / 2 / 6 / 3` | `105 / 20 / 6 / 4` | **`E>=105, S>=6, PB>=4`** | Unlocks R117 2-PB (`-359f`) AND R118 fast damage shaft (`-332f`). |
| Ridley entry | R121 | `161 / 2 / 7 / 0` | `211 / 20 / 10 / 4` | **`E>=190, S>=9`** | Cuts Ridley back to `≤4,100f` and exits `E>=200, PB>=4` for escape. |
| Draygon exit | R163 | `188 / 7 / 1 / 3` | `179 / 6 / 3 / 4` | **`E>=175, M>=6, S>=3, PB>=3, BS=1`** | Preserves R165 spark (`E>=65`) AND skips R173 Red Fish pipe (`-172f`)! |
| Gunship Skip | R178 | `83 / 7 / 2 / 2` | `81 / 10 / 4 / 3` | **`E>=65` & (`S>=3` or `S>=2, M>=5`)** | Keeps direct `460f` Landing Site sprint (never `1,515f` ship refill). |

---

## 5. RNG-Lookahead Drop-Harvesting Strategy (Clean-Compliant)

Under [CLEAN_TRACK.md](../CLEAN_TRACK.md) and [RNG.md](../RNG.md), **zero RAM writes and zero idle entry padding** are allowed, but **save/restore lookahead over legal movement/shot timing inside a room** is 100% Clean and bit-exact in `fastcore`.

Where a 5–30 frame variation in **shot frame, jump timing, or enemy kill frame** rolls a high-value drop (`+20 HP`, `+2 M`, `+2 S`, or `+1 PB`), we score `(drop_value, -frames)` from the live snapshot instead of purely `-frames`:

| Priority | Row | Target Enemies | Desired Drop | Lookahead Lever | Replaces Slow Session |
|---|---|---|---|---|---|
| **P1** | **R31** Green Pirates | Green Pirates (`0xF693`, 90 HP) | `0 dmg` (+ optional `+2 M` if Missile kill) | Jump/shot timing during descent | Unlocks R44 (`-197f`), R53, R66 |
| **P1** | **R39** Green Hill Zone | Geemers (`0xF253`, 10 HP) + Sidehopper (`0xD93F`) | **`+2..4 M` + `+HP`**, `0 dmg` | Beam shot frame while running east | Eliminates Norfair `M=0` crisis |
| **P1** | **R45** Caterpillar | Ledge Cacatac / Beetoms | **`+2 S`** (already partial in `alpha_pb_escape.py`) | Shot timing during climb | Unlocks R52 1-Super eye (`-213f`) |
| **P1** | **R53** Phantoon | Phantoon flames & death drops | **`E>=175, M>=10, S>=4, PB>=3`** | `drop_wait` kill-frame window (`combat/phantoon.py`) | Eliminates R66 (`-202f`) + R83 (`-188f`) |
| **P2** | **R66 / R68** Kihunter / Cat | Crateria Kihunters / Caterpillar | **`+1 PB` / `+2 S`** | Shoot while passing (only if `PB<3`) | Replaces R92/R109 PB shortage |
| **P2** | **R80 / R83 / R86** Norfair | Sova / Zeelas / Funes | **`+4..6 M`** | Shoot on the move during climb | Eliminates R95/96/100 dry-ammo tax |
| **P2** | **R109** Kronic Boost | Violas during PB blast | **`+2 PB` (exit `PB4`)** | PB detonation / collect frame | Unlocks R117 2-PB (`-359f`) |
| **P2** | **R121 / R123** LN Farming | Gamets / Drops | **`+40 HP, +2 PB`** | Kill frame during climb | Unlocks R130 damage boost (`-144f`) |
| **P3** | **R158** Botwoon | Botwoon death drops | **`+10..12 M, +120 HP, S>=5`** | Kill-frame drop lookahead (like Phantoon) | Feeds Draygon Missile kill (`-369f`) |

---

## 6. Sub-41:00 Campaign Roadmap (`151,371f → ≤147,599f`, `-3,772f` Needed)

### Wave 0 — Fold Already-Built & Verified Pending Wins into `prkd_v10_rows` (`~-900f` to `-1,100f`)
Already in the working tree (only blocked from chaining cleanly by economy/entry bugs):
1. **R145–R181 late movement pass (verified `-276f` chained + R156 `-58f` + R170 `-40f` + R174 `-55f` = `~-400f`):** Fold straight into `prkd_v10_rows`, tune R182 Statues Hallway (`391f → ≤352f`), verify R154 `-7f`.
2. **R34–R35 Early Supers (`-104f`) + R57/R59/R60/R63 Gravity (`-235f`) + R69 Hellway (`-55f`) + R99/R101/R106 (`-100f`):** Fold once Wave 1 fixes the early HP/Missile economy so Phantoon doesn't regress!

### Wave 1 — Early Economy Unlock: R31 + R39 → R44 → R52–R53 → R66 (`~-800f` to `-1,100f` net)
1. **R31 Green Pirates Shaft:** Replace `-60 HP` TAS damage-boost follow with clean 0-damage descent (`+20..40f` cost, `+60 HP` saved).
2. **R39 Green Hill Zone:** Shoot 10-HP Geemers + dodge/kill Sidehopper with RNG drop lookahead (`+40..70f` cost, **`+40..50 HP` & `+2..4 M` saved**).
3. **Chain R31–R68 live:** Collect R44 fast `-197f` (now at `E>=130`, zero `low_entry_hp` Phantoon penalty!), test R45 Super drop + R52 Super-eye (`-213f`) + R53 Phantoon drop-ranked kill (`-200f`) + R58 Attic early PB (`-200f`) + R66 direct crossing (`-202f`).

### Wave 2 — Upper Norfair & Lower Norfair Economy: R80–R132 (`~-1,100f` to `-1,500f` net)
1. **R80–R82 Hi-Jump loop (`-250f`):** Track Sova from RAM on R82 so `R80_PB_SOVA_SKIP` works cleanly.
2. **R93–R100 Cathedral → Bat Cave (`-250f`):** Arriving with `M>=10` from Wave 1 eliminates Super burns and Bat Cave slowdowns.
3. **R109 / R113 / R115 (`+PB, +50 HP`):** Fix R113 0-damage prep timing; search 0-damage R115 Worst Room climb (`+50 HP`); exit R113 with `PB5`.
4. **R117–R118 + R122–R130 (`-800f+`):** Unlock R117 2-PB (`-359f`), R118 fast damage shaft (`-332f`), optimize R126–R127 escape (`-300f`, starting from attempt 420's `-136f` R126 lead!), and R130 damage boost (`-144f`).

### Wave 3 — Maridia Bosses, Everest & Tourian Polish (`~-800f` to `-1,100f` net)
1. **R152–R153 Main Street / Fish Tank (`-90f`):** Mid-air Fish Tank kick.
2. **R158 Botwoon (`-250f`):** Faster opening/shot cycle + Missile/HP drop lookahead (target `M>=15, S>=5`).
3. **R163 Draygon (`-300f`):** Missile-fueled turret/spark preserving `S>=3, E>=175, BS=1`.
4. **R172–R173 Everest + Red Fish (`-300f`):** Zero-damage Everest (`475f`) + skip Red Fish pipe (`-172f`) using Draygon's `S>=3`.
5. **R191 Big Boy Baby Skip (`-120f`):** Tighten wake/approach timing.

**Conservative Sum:** Wave 0 (`-900f`) + Wave 1 (`-900f`) + Wave 2 (`-1,200f`) + Wave 3 (`-900f`) = **`-3,900f` (`-65.0s`) → `~40:57.85` matched** (clears sub-41:00!).
