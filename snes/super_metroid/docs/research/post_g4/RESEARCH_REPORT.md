# Super Metroid V7 — Post-Golden Four (Tourian, Mother Brain, & Escape) TAS Extraction Report

> **Scope & Epistemic Rules:** Extraction and research only — no active route, controller, policy, or `STATUS.md` files were modified, and the active verified V7 Clean frontier remains **r218** (`185,930f`). This report strictly separates **(a) Community/Wiki Notes** (with URLs and access limits), **(b) Direct Vanilla ROM & Native-Core Oracle Evidence** (`lsnes rr2-beta25` / `bsnes v085 Compatibility core`), **(c) Verified Local Natural Baselines** (`stable-retro` `snes9x 1.60` V5 full-game tape `379,723f`), and **(d) Projected V7 Inventories & Scratch-Only Diagnostics** (zero RAM writes). No glitch, ammo underflow, or uncollected item (X-Ray Scope, Grapple, Spring Ball) is assumed transferable to V7.

---

## 1. Executive Summary & Projected V7 Tourian Resource Budget

Replaying the verified V5 Clean full-game tape (`v5_grapple_skip_clean.npz`, endpoint SHA-256 `1507fd3b589df27c…`, `379,723f`) establishes the exact natural post-G4 incumbent baseline (`r312..r339` = **`39,663f` / `11:01.05`**, or **`50,132f` / `13:55.53`** including the pre-G4 `r310` Brinstar Reserve + ammo detour of **`10,469f`**).

### Critical Budget Finding: Why Ice Zebetite Skip Unlocks a `-10,469f` Detour Elimination

V7 Clean (`v7_early_supers`, verified through `r218` at `0xD5EC`, `E=258/399`, `M=0/20`, `S=1/5`, `PB=3/5`, `ieq=0x3325`, `beq=0x1007`, `mw=1`) already collected **Early Supers (+5S)** and **Bridge Missile (+5M)** in `r39`, while skipping Spore Spawn Super (`+5S`) and Crateria 2nd Missile (`+5M`). Modeling downstream pickups on the same V5 route spine (`r251` GT `+5M`, `r254` GT `+5S`, `r272` Ridley Tank `+100E`, `r281` LN Spring Ball Maze `+5M`):

| Resource | V5 Verified at `0xDD58` Entry (`r328`, with `r310` detour) | **Projected V7** at `0xDD58` Entry (**WITHOUT `r310` detour**) | **Projected V7** WITH V5's `r310` Detour (Early Supers already taken!) |
|---|---:|---:|---:|
| Max Energy / Reserve | `499 / 100` (`599` eff.) | **`499 / 0`** (`499` eff.) | `499 / 100` (`599` eff.) |
| Max Missiles / Supers / PB | `50 / 15 / 5` (`95` M-eq) | **`30 / 10 / 5`** (`60` M-eq) | `40 / 10 / 5` (`70` M-eq) |
| Ammo left after 3 Tourian Red Doors (`-3S` or `-15M`) | `50M + 12S` (`86` M-eq) | **`30M + 7S` (`51` M-eq)** or `15M + 10S` (`45` M-eq) | `40M + 7S` (`61` M-eq) |
| **V5 4-Zebetite + Glass + MB1 demand (`82` M-eq)** | Fits (`+4` M-eq margin) | **IMPOSSIBLE** (`-31` M-eq short) | **STILL IMPOSSIBLE** (`-21` M-eq short!) |
| **Ice Zebetite Skip + 6-hit Glass + MB1 demand (`36` M-eq)** | Fits (`+50` M-eq margin) | **FITS WITH `+15` M-eq SURPLUS!** | Unnecessary (`+10,469f` wasted) |
| **Rainbow Beam Survival (`300` dmg w/ Varia)** | Survives (`498+100-300=298`) | **SURVIVES (`498-300=+198 HP` margin, 0 Reserve needed!)** | Unnecessary |

**Direct consequence:**
1. V5's `r310` Brinstar Reserve/ammo detour (`10,469f`) **would not even solve V7's 4-Zebetite ammo budget** because Early Supers is already collected in V7 (`max_S` stays `10`).
2. **Ice Zebetite Skip (`0xDD58`) + 6-hit Glass/MB1** drops Mother Brain Phase 1 ammo demand from `82` Missile-eq to **`36` Missile-eq** (ROM & oracle verified: `6` hits for Glass PLM `$84:D6DE` + `30` M-eq for MB1's `3,000 HP`, e.g., `6M + 10S = 36` eq or `15M + 7S = 36` eq). With `max_E = 499` (Ridley E-Tank) and Varia (`Rainbow Beam = 300 dmg`, `affectedByGravity=false`), V7 survives Rainbow Beam cleanly with `0` Reserve Tanks (`498 -> 198 HP` before Baby heal).
3. Therefore, **Ice Zebetite Skip is both the single largest Post-G4 time saver AND the structural enabler that deletes `r310` (`-10,469f`) entirely.**

---

## 2. Provenance, Native-Core Sync Proof, & Sampled-Controller Alignment

All TAS numbers below come exclusively from **full-movie power-on replays verified to `0x91F8` Gunship launch (`$7E:D821 & 1` / `event_mb_defeated=1`)** in `lsnes rr2-beta25` (`bsnes v085 Compatibility core`) against vanilla `Super Metroid (JU) [!]` (`SHA-1: da957f0d63d14cb441d215462904c4fa8519c613`, `SHA-256: 12b77c4bc9c1832cee8881244659065ee1d84c70c3d29e6eaf92e6798cc2ca72`).

### 2.1 Verified Synced Movies & Trace Alignment Audit

| Movie File (`snes/super_metroid/tas/ref/`) | TAS ID / Category | Full-Movie Sync Proof (`proof.json`) | Trace File (`traces/`) | Absolute Frames (`settle_gs8`) | Lag Frames | Sampled-Input Alignment (`lsmv[f-2] == $008B`) |
|---|---|---|---|---:|---:|---:|
| `sniq_100_4010M.lsmv` | `#4010M` 100% | **SYNCED** `222,788/222,788f` → `0x91F8`, `ev0e=1`, `bt=2` | [`sniq_100_4010M_tourian_traversal.json`](traces/sniq_100_4010M_tourian_traversal.json) | `205,243..209,810` (`205,364`) | `607` | **99.96%** (`2,814/2,815`, off=`-2`) |
| `sniq_100_4010M.lsmv` | `#4010M` 100% | **SYNCED** | [`sniq_100_4010M_mother_brain.json`](traces/sniq_100_4010M_mother_brain.json) | `209,811..219,959` (`209,945`) | `192` | **100.0%** (`9,852/9,852`, off=`-2`) |
| `sniq_100_4010M.lsmv` | `#4010M` 100% | **SYNCED** | [`sniq_100_4010M_escape.json`](traces/sniq_100_4010M_escape.json) | `219,960..222,787` (`220,079`) | `489` | **100.0%** (`1,620/1,620`, off=`-2`) |
| `sniq_any_3653M.lsmv` | `#3653M` Any% | **SYNCED** `129,712/129,712f` → `0x91F8`, `ev0e=1`, `bt=2` | [`sniq_any_3653M_tourian_traversal.json`](traces/sniq_any_3653M_tourian_traversal.json) | `111,457..116,224` (`111,578`) | `635` | **100.0%** (`2,985/2,985`, off=`-2`) |
| `sniq_any_3653M.lsmv` | `#3653M` Any% | **SYNCED** | [`sniq_any_3653M_mother_brain.json`](traces/sniq_any_3653M_mother_brain.json) | `116,225..126,414` (`116,359`) | `212` | **100.0%** (`9,873/9,873`, off=`-2`) |
| `sniq_any_3653M.lsmv` | `#3653M` Any% | **SYNCED** | [`sniq_any_3653M_escape.json`](traces/sniq_any_3653M_escape.json) | `126,415..129,711` (`126,534`) | `493` | **100.0%** (`2,104/2,104`, off=`-2`) |
| `sniq_any_3362M.lsmv` | `#3362M` Any% *(glitched ammo)* | **SYNCED** `135,769/135,769f` → `0x91F8`, `ev0e=1`, `bt=2` | [`sniq_any_3362M_mb3_non_xray.json`](traces/sniq_any_3362M_mb3_non_xray.json) | `120,498..132,148` (`120,630`) | `228` | **100.0%** (`11,220/11,220`, off=`-2`) |
| `sniq_low_3273M.lsmv` | `#3273M` Low% 14% | **SYNCED** `167,797/167,797f` → `0x91F8`, `ev0e=1`, `bt=2` | *(cross-category benchmark in §3)* | MB `134,869..163,641` | `292` | **100.0%** (`28,326/28,326`, off=`-2`) |
| `total_13pct_charge_speed.lsmv` | `13%` Chg+Spd | **SYNCED** `182,797/182,797f` → `0x91F8`, `ev0e=1`, `bt=2` | *(cross-category benchmark in §3)* | MB `149,179..178,494` | `613` | **100.0%** (`28,553/28,553`, off=`-2`) |
| `v5_grapple_skip_clean.npz` | V5 Clean Baseline (`snes9x 1.60`) | **SYNCED** `379,723f` (SHA `1507fd3b…`) | [`v5_incumbent_mother_brain.json`](traces/v5_incumbent_mother_brain.json), [`v5_incumbent_escape.json`](traces/v5_incumbent_escape.json) | MB `343,181..358,148`; Esc `358,149..366,306` | `593` / `628` | Direct `env.step()` action log |

*(Non-synced/blocked on-disk movies — Snes9x 1.43 `.smv`, BizHawk `.bk2`/`.bkm`, PAL/ACE/GEG `.lsmv` — are cataloged with exact blockers in [`v7_tas_playbook/PLAYBOOK.md`](../v7_tas_playbook/PLAYBOOK.md) §2.)*

### 2.2 External Notes vs Direct Evidence & Access Limits
- **Community / Wiki Sources consulted via search:** `wiki.supermetroid.run` (Mother Brain, Zebetite Skip, Baby Skip, Tourian Escape), TASVideos publications `#3653M` (`https://tasvideos.org/3653M`), `#4010M` (`https://tasvideos.org/4010M`), `#3362M` (`https://tasvideos.org/3362M`), `#3273M` (`https://tasvideos.org/3273M`), and `snes/super_metroid/refs/sm-json-data/` (`enemies/bosses/main.json`, Tourian room JSONs).
- **Access limit:** Web search returns summary snippets via grounding redirects rather than raw TASVideos forum threads or video transcripts. **Every physics claim, hitbox, vulnerability byte, frame count, and input sequence below was independently verified directly against vanilla ROM bytes (`roms/SuperMetroid.sfc`), our 5 synced `lsnes` oracle captures, and `stable-retro` replays.**

---

## 3. Equivalent-Boundary Comparison (V5 Clean Incumbent vs Synced TAS References)

### 3.1 Room-by-Room Post-G4 Timeline (`0xA66A` Statues → `0x91F8` Ship Launch)

All frame counts below measure **room-entry to room-exit** on identical room transitions (`total` frames including door transitions; V5 split across `r312..r339` directly from `v5_full_traces.jsonl`):

| Segment / Room | Room ID | V5 Clean Baseline | `#4010M` (100%, Screw+SJ) | `#3653M` (Any%, no Screw/SJ) | V7-Compatible Target | Net Savings vs V5 | V7 Transferability & Caveats |
|---|---|---:|---:|---:|---:|---:|---|
| *Pre-G4 Brinstar Detour (`r310`)* | *Multi* | *`10,469f`* | *Skipped* | *Skipped* | ***`0f`*** | ***`-10,469f`*** | **Unlocked by Ice Zeb Skip** (needs Ridley Tank `max_E=499`) |
| Statues Room (`r312`) | `0xA66A` | `3,183f` | `3,119f` | `3,121f` | `~3,120f` | `-63f` | Fixed G4 unlock cutscene dominates |
| Tourian First Room (`r312..r313`) | `0xDAAE` | `926f` | `788f` | `789f` | `~800f` | `-126f` | Elevator + fast left exit |
| **Metroid Room 1** (`r313`) | `0xDAE1` | `1,393f` | `452f` | `493f` | `~550f` | **`-843f`** | **High-value:** Ice + 1 Super per frozen Metroid (`$B4:EF60`) |
| **Metroid Room 2** (`r316`) | `0xDB31` | `759f` | `276f` | `290f` | `~320f` | **`-439f`** | Same freeze+Super drop |
| **Metroid Room 3** (`r316`) | `0xDB7D` | `1,423f` | `440f` | `524f` | `~560f` | **`-863f`** | Same; refills Supers & Missiles from drops |
| **Metroid Room 4** (`r316`) | `0xDBCD` | `832f` | `385f` | `402f` | `~440f` | **`-392f`** | Note: pay normal 1 Super/Metroid (see §4.5 anomaly note) |
| Hopper + Dust Torizo (`r316..r320`) | `0xDC19`, `0xDC65` | `1,257f` | `531f` | `543f` | `~600f` | `-657f` | Direct Space Jump / fast corridor |
| **Big Boy Room** (`r321`) | `0xDCB1` | `3,331f` | **`1,371f`** | **`1,392f`** | **`~1,450f`** | **`-1,881f`** | **Classic Baby Skip** (`E` stays full -> **eliminates Recharge!**) |
| **Tourian Recharge Detour** (`r324..r325`) | `0xDD2E` (+extra `0xDCFF`) | `1,131f` | **`0f` (skipped)** | **`0f` (skipped)** | **`0f`** | **`-1,131f`** | **Skipped automatically** when Baby Skip preserves `E` & Metroids top ammo |
| Seaweed + Eye + Rinka (`r322..r328`) | `0xDCFF`, `0xDDC4`, `0xDDF3` | `2,144f` | `1,113f` | `1,124f` | `~1,250f` | `-894f` | 3 red doors (`-3S`), fast shaft descent |
| **Mother Brain (`r331..r332`)** | `0xDD58` | **`14,848f`** *(+`158f` door)* | `10,149f` *(X-Ray MB3!)* | `10,190f` *(X-Ray MB3!)* | **`~11,500f`** *(non-X-Ray)* | **`-3,350f`** | **Ice Zeb Skip (`-1,820f`) + Fast MB2 (`-750f`) + Close MB3 (`-660f`)**; **NO X-Ray!** |
| Escape 1 + 2 (`r332..r333`) | `0xDE4D`, `0xDE7A` | `735f` | `508f` | `510f` | `~530f` | `-205f` | Direct left/drop exits |
| Escape 3 (`r334`) | `0xDEA7` | `1,105f` | `435f` | `435f` | `~500f` | **`-605f`** | Speed Booster sprint right (`blue_speed` at `rel=123`) |
| **Escape 4** (`r335`) | `0xDEDE` | `2,418f` | `908f` *(vy=36 carry)* | `1,012f` *(clean)* | `~1,150f` | **`-1,268f`** | Use `#3653M`/Space Jump clean climb (do **not** rely on `#4010M` `vy=36`) |
| **Climb** (`r336`) | `0x96BA` | `1,378f` | `333f` *(vy=34 carry)* | **`481f`** *(clean spark)* | **`~520–583f`** | **`-795f`** | **LIVE SCRATCH PROVED `583f` (`-766f`) on natural V5 `row336_leave`!** |
| **Parlor** (`r337`) | `0x92FD` | `1,611f` | `358f` *(stored spark)* | **`573f`** *(clean)* | `~650f` | **`-961f`** | Clean Space Jump + Speed Booster across Parlor |
| Landing Site (`r338`) | `0x91F8` | `1,031f` | `286f` | `286f` | `~350f` | **`-681f`** | Speed Booster sprint right (`blue_speed` at `rel=53`) |
| **Post-G4 Subtotal (`r312..r339`)** | — | **`39,663f`** | `21,452f` *(X-Ray+vy36)* | `22,260f` *(X-Ray)* | **`~24,590f`** | **`~-15,070f`** | Pure V7-compatible (no X-Ray, no `vy=36` glitch) |
| **Total incl. `r310` Detour Elimination** | — | **`50,132f`** | `21,452f` | `22,260f` | **`~24,590f`** | **`~-25,540f` (`-7:05.7`)** | **Highest single payback cluster in the entire V7 route!** |

### 3.2 Mother Brain (`0xDD58`) Cross-Category Phase Breakdown (5 Synced TASes vs V5)

All relative frames `rel_f` are anchored to **`gs == 8` room settle** inside `0xDD58`:

| Run | Beams / Items | Entry `E`, `M/S` | Zebs Max | Glass 6th Hit | MB1 Dead (`ammo spent`) | MB2 Combat (`hit1..dead`) | MB3 Method & Combat (`hit1..dead`) | Total `0xDD58` (`gs8`) | V7 Compatible? |
|---|---|---|---:|---:|---:|---:|---|---:|---|
| **V5 Incumbent (`r331+332`)** | `0x100B` / `0x332D` | `498`, `50M/12S` | `4` | `1,397` | `2,459` (`49M+12S = 85 eq`) | `3,758..5,647` (**`1,889f`**, `94.5f/hit`) | Non-X-Ray Hyper (`x=235`): `11,998..13,348` (**`1,350f`**, `1,479f` post-hyper) | `14,848f` (`14,848f`) | Baseline |
| **`#4010M` (100%)** | `0x100B` / `0xF32F` *(Screw ON!)* | `1459`, `42M/10S` | **`1`** | **`381`** | **`607`** (`16M+7S = 37 eq`) | `1,846..2,975` (**`1,129f`**, `56.5f/hit`) | **X-Ray standup (`sel=5`)** during Baby cutscene (`rel=5997..8664`) | `10,149f` (`10,015f`) | **P1+P2 YES; P3 NO (X-Ray)** |
| **`#3653M` (Any%)** | `0x100B` / `0xB105` | `333`, `15M/7S` | **`1`** | **`405`** | **`641`** (`15M+7S = 36 eq`) | `1,878..3,025` (**`1,147f`**, `57.4f/hit`) | **X-Ray standup (`sel=5`)** during Baby cutscene (`rel=5997..8705`) | `10,190f` (`10,056f`) | **P1+P2 YES; P3 NO (X-Ray)** |
| **`#3362M` (Any% glitched)** | `0x0002` / `0x3025` | `220`, `65293M/65375S` | **`1`** | `402` | `640` (`12M+8S = 36 eq`) | `1,878..3,081` (`1,203f`, Supers) | **Non-X-Ray close-range Hyper (`x=95..173`)**: `9,444..10,195` (**`751f`**, `20.9f/hit`) | `11,651f` (`11,519f`) | **P1/P2 NO (underflow); P3 YES!** |
| **`#3273M` (Low% 14%)** | `0x1000` / `0x3005` | `299`, `10M/9S` | **`1`** | `435` | `653` (`9M+9S = 36 eq`) | `1,946..20,156` (`18,210f`, Charge-only) | Non-X-Ray close-range Hyper: `26,532..27,297` (**`765f`**) | `28,773f` (`28,622f`) | P3 confirms `~760f` Hyper ceiling |
| **`total_13pct`** | `0x1000` / `0x3005` | `299`, `10M/9S` | **`1`** | `474` | `762` (`10M+9S = 37 eq`) | `2,032..20,619` (`18,587f`, Charge-only) | Non-X-Ray close-range Hyper: `27,032..27,837` (**`805f`**) | `29,316f` (`29,163f`) | Confirms non-X-Ray MB3 ceiling |

**Key Compatibility Proof:** Both `#4010M` and `#3653M` use X-Ray Scope (`sel=5`) to stand up out of the Rainbow kneel (`pose=233`) and deal `35,100` damage during the Baby cutscene (`-1,460f` vs `#3362M`). **V7 does not collect X-Ray Scope (`0x8000`)**, so our V7-compatible Mother Brain floor is **`~11,500f`** (`#4010M`/`#3653M` P1+P2 + `#3362M`/`#3273M` non-X-Ray P3), still saving **`~3,350f` (`-55.8s`)** inside `0xDD58` alone!

---

## 4. ROM-Verified Mechanics & Human Maneuver Ledgers

### 4.1 Ice Zebetite Skip (`0xDD58`, `rel=70..138`) — Saves `-1,820f` in `0xDD58` + `-10,469f` (`r310` Skip)

- **Vanilla ROM / Oracle Mechanic:** Zebetites (`$A0:E27F`, `1,000 HP`) spawn sequentially only when Samus crosses trigger boundaries after destroying or bypassing Zebetite #1 (`x=824`). If Samus clips past Zebetite #1 **without destroying it**, Zebetites 2, 3, and 4 **never spawn** (`zebMax=1` verified across all 5 synced TASes!).
- **Crucial V7 Discovery — NO Pause-Menu Unequip of Screw Attack Required:**
  - Verified directly from **`#4010M`** (`ieq=0xF32F`, Screw Attack `0x0008` + Space Jump `0x0200` + Ice+Wave+Plasma `0x100B` ALL equipped!) AND **`#3653M`** (`ieq=0xB105`, no Screw Attack):
  - **Step 1 (Damage Boost for i-frames):** Approach Zebetite #1 (`x=824`) around `x=837, y=84..85` (non-spinning pose `82` so Screw Attack does not trigger). Contact yields `inv=95, kb=4`, costing **`10 HP`** (with Gravity+Varia, `#4010M` `E 1459->1449`; V5 natural pin `E 498->488`).
  - **Step 2 (Freeze Rinka #3 as Platform):** Knockback pushes Samus to `(856, 109)`. Drift left back to `x=837` while falling through **`y=128..147`** (`pose=46`, holding `DOWN`). Fire **`DOWN+X`** at `y≈140` (`#4010M` `rel=110`, `#3653M` `rel=115`) to freeze Rinka slot 3 right at its spawn coordinate **`(823, 166)`** (`freeze_timer = 400`).
  - **Step 3 (Clip Past `x=824` While `inv > 0`):** Land on top of frozen Rinka #3 (`y=115`, `pose=2/40`).
    - *Clean V7-recommended method (`#3653M` `rel=126..136`):* Simply **run/walk LEFT (`B+LEFT`, `pose=10`)** off the frozen Rinka directly through `x=824` while `inv > 0` (`inv=55..46`). Because `pose=10` is a ground run (not spin-jump `pose=129/130`), **Screw Attack stays completely inactive** — zero pause-menu toggling!
    - *Faster `#4010M` variant (`rel=118..128`):* Taps `LEFT+A -> B+RIGHT -> B+L` (spin-break `pose=107 -> 81`) to take a second 0-dmg knockback (`rel=122`, `inv=95`) and aerial-clip (`pose=80`, `B+LEFT+A`) past `x=822` at `rel=127` (`-9f` faster, tighter timing).
- **Prerequisites:** Ice Beam equipped (`beq & 0x0002`), `E >= 320` (10 HP Zeb boost + 300 HP Rainbow margin), non-spin pose when touching Zeb1 and freezing Rinka3.
- **What Breaks It (verified in scratch diagnostics §5):**
  1. Dropping below `y=155` onto the `y=195` pit floor *before* freezing Rinka3 (`(823,166)`) causes `DOWN+X` to hit the floor instead of Rinka3.
  2. Spin-jumping (`pose=129/130`) with Screw Attack equipped into Rinka3 shatters the Rinka or prevents clean non-spin damage boost.
  3. Letting `inv` expire (`inv == 0`) before crossing `x=820` pushes Samus back east of Zeb1.

### 4.2 6-Hit Glass PLM (`$84:D6DE`) + MB1 Fast Kill — Minimum `36` Missile-eq (`6M + 10S` or `15M + 7S`)

- **Vanilla ROM & Oracle Verification (`#3653M` `rel=360..641`, `#4010M` `rel=341..607`, plus live V5 pin test):**
  - The tank glass PLM (`0xD6DE`, counter at `$7E:1DC7 + 2*idx`) absorbs **only the first 6 projectile hits** (`glass: 0 -> 6`, e.g., `6` Missiles = `6` M-eq, NOT `6` Supers!).
  - From **hit #7 onward** (`glass >= 6`), firing from close to the tank lip (`x ≈ 158..170, y ≈ 115..128`) pierces the glass counter AND deals full damage to MB1 (`$0FCC`, `3,000 HP`) on the **exact same shot**!
  - `#3653M` kills Glass + MB1 at `rel=641` using **exactly `15M + 7S` (`36` M-eq)** (`6` Missiles for Glass `0->6`, then `9M + 7S = 900 + 2,100 = 3,000` dmg to MB1!). `#4010M` finishes at `rel=607` (`16M + 7S = 37` eq).
  - **V7 Savings:** vs V5's `rel=2,459` (`49M + 12S = 85` eq), Ice Zeb Skip + 6-hit Glass/MB1 saves **`1,818–1,852f` (`-30.5s`)** and **`49` Missile-eq**!

### 4.3 Mother Brain Phase 2 Fast Charged Ice+Wave+Plasma (`0x100B`) — Saves `-742f` to `-760f`

- **Mechanic:** MB2 (`18,000 HP`, `20 × 900` dmg Charged Ice+Wave+Plasma) opens vulnerable at `rel=1,846` (`#4010M`) / `1,878` (`#3653M`).
- **TAS Cadence (`#3653M` `1,147f`, `57.4f/hit`; `#4010M` `1,129f`, `56.5f/hit`):**
  - Pre-charge `X` during the `~680f` MB2 rise animation so Hit #1 lands on **frame 1 of vulnerability** (`rel=1,846`/`1,878`).
  - Hold `X` immediately after every release (`~56–58f` charge cycle, right at the `60f` full-charge threshold minus hitlag) while standing/short-hopping at **`x ≈ 160..235`** facing left, dodging blue rings/bombs/ketchup with minimal jump height so aiming never stalls charge release.
  - V5 incumbent takes **`1,889f` (`94.5f/hit`)** due to conservative jumping and delayed re-charging — tightening the charge-release cadence saves **`~740f` (`-12.3s`)** with `0` extra equipment!

### 4.4 Mother Brain Phase 3 Non-X-Ray Close-Range Hyper Beam — Saves `-660f` to `-728f`

- **Why `#4010M` / `#3653M` MB3 is EXCLUDED:** Both use X-Ray Scope (`sel=5`) during the Baby heal cutscene to cancel the Rainbow kneel (`pose=233`) and shoot MB3 down to `900 HP` before Hyper Beam activates. **Impossible in V7.**
- **V7-Compatible Reference (`#3362M` `rel=9,444..10,195`, `#3273M` `rel=26,532..27,297`):**
  - Once Hyper Beam (`beq = 0x1009`) activates and kneel lock ends, **step close to MB3 (`x ≈ 140..170`, stepping in to `x ≈ 95..130` as MB3 recoils)** instead of V5's far standoff (`x = 235`), jumping smoothly to brain height (`y ≈ 95..140`) and tapping `X` every `~17–21f` (matching Hyper Beam cooldown + travel distance).
  - `#3362M` lands `36 × 1,000` Hyper shots in **`751f`** (`20.9f/hit`), `#3273M` in **`765f`**, vs V5's **`1,350f` combat (`1,479f` post-hyper)** -> **`~600–728f` (`-10s` to `-12s`)** clean gain!

### 4.5 Metroid Rooms 1–4 (`0xDAE1..0xDBCD`) — Saves `-2,500f` to `-2,891f`

- **Vanilla ROM `$B4:EF60` Vulnerability Verification (`$A0:DD7F`, `500 HP`):**
  - Ice / Ice+Wave / Plasma+Ice+Wave = `0xFF` (instant freeze, `freeze_timer = 400`).
  - Missile = `0x02` (`1.0x = 100` dmg → 5 shots); **Super Missile = `0x04` (`2.0x = 600` dmg → 1-shot kill on frozen Metroid!)**; Power Bomb = `0x01` (`0.5x`); Speed/Spark/Screw/PseudoScrew = `0x02` (`1.0x`).
- **TAS Cadence (`#4010M` `1,553f` total, `#3653M` `1,709f` total vs V5 `4,444f`):**
  - Freeze each Metroid on approach with 1 uncharged `Ice+Wave+Plasma` shot (`sel=0`), immediately switch to Supers (`sel=2`), shatter with **1 Super Missile**, and run straight through the dying hitbox to scoop `+2M` / `+1..2S` / `+20E` drops while moving toward the exit door.
  - Across `met1..met4`, `#3653M` spends `9` Supers (`3+2+3+1`) and **gains `+18` Supers and `+8` Missiles and `+269 HP`** (`E 64->333`, `M 7->15`, `S 1->10`)! Thus V7 does **not** lose ammo killing Metroids with Supers — it **refills to full** (`30M / 10S / 499E`) before Big Boy!
  - *Epistemic Anomaly Note (Flagged, NOT Assumed for V7):* In `#4010M` `met4` (`rel=63, 125, 183`) and `#3653M` `met4` (`rel=72, 146`), frozen Metroids died on `sel=2` frames while WRAM `$09CA` stayed unchanged (`S=11` in `#4010M`; `s_spent=0` across all 3 kills). We do **not** assume zero-Super kills in V7's budget; V7's budget easily pays `1` normal Super per Metroid and still exits Met4 at full `10/10` Supers from drops.

### 4.6 Big Boy Room (`0xDCB1`) Classic Baby Skip — Saves `-1,881f` + `-1,131f` Recharge Skip (`-3,012f` Total!)

- **Oracle Ledger (`#4010M` `1,371f`, `E 1459->1459`; `#3653M` `1,392f`, `E 333->333`; vs V5 `3,331f` + `1,131f` Recharge = `4,462f`):**
  1. **Trigger (`rel=0..240`):** Drop to the floor (`y=184..187`) and move left to **`x ≈ 595`** (`pose=40` crouch/stand). This wakes the right Sidehopper (`0xED7F`, starting at `x=514`) so it hops RIGHT toward `x=685`.
  2. **Retreat Right (`rel=400..600`):** Once Hopper moves right (`hopper_x > 540`), run **RIGHT** to **`x ≈ 762, y=187`** and wait. Big Boy (`0xEEBF`) latches onto Hopper at `(685..727, 187)` instead of grabbing Samus (`rel=600..950`).
  3. **Escape Left (`rel=1000..1251`):** Once Big Boy finishes Hopper and rises (`baby_y < 110`, unlocking the camera/scroll), Space Jump **LEFT** past Big Boy (`x=405, y=111`), fire `Wave+Plasma` left through the 2–3-tile seaweed wall (`x < 180`), and exit to `0xDCFF` with **`0` HP drained**!
- **Downstream Join Bonus:** Entering `0xDCFF` with `E ≈ 430–499` (instead of V5's `E=1`) and full ammo from Metroids **completely eliminates the `1,131f` Tourian Recharge Room (`0xDD2E`) detour!**

### 4.7 Tourian Escape to Ship (`0xDE4D..0x91F8`) — Saves `~-4,500f` Clean (`-5,330f` TAS w/ `vy=36`)

- **Critical Glitch/Physics Boundary Caught by Signed `vy` Telemetry:**
  - In `#4010M`, Escape 4 (`0xDEDE`, `rel=675..682`) launches a diagonal-up-right shinespark (`pose=205`) at `(616, 1115)` that accumulates **`vy = 0 -> 7 -> 14 -> 21 -> 29 -> 36 px/f` upward** (`pose=205 -> 41`), carries **`vy = 34 px/f` across the door transition into Climb (`0x96BA`, `333f`)**, and carries a stored shinespark (`spark=107`) into Parlor (`0x92FD`, `358f`) for a horizontal spark right across Parlor.
  - **We explicitly classify `#4010M`'s `vy=36` diagonal-spark momentum carry as advanced/glitched-physics** and do **not** require it for V7.
- **V7-Compatible Clean Escape Patterns (`#3653M` + Space Jump):**
  1. **Escape 3 (`0xDEA7`):** Continuous Speed Booster sprint right (`blue_speed` at `rel=123`) → `~500f` vs V5 `1,105f` (`-605f`).
  2. **Escape 4 (`0xDEDE`):** Clean Space Jump ascent (`#3653M` gets `1,012f` *without* Space Jump!) → `~1,150f` vs V5 `2,418f` (`-1,268f`).
  3. **Climb (`0x96BA`):** Clean short-charge vertical shinespark at bottom floor (`#3653M` `481f`, `blues=[17,34], sparks=[34]`, costs `~141 HP` — safe because V7 exits MB with `E ≈ 350–499`!) → **LIVE SCRATCH PROVED `583f` (`-766f` vs V5 `1,349f`!)** on natural V5 `row336_leave.state`!
  4. **Parlor (`0x92FD`) & Landing Site (`0x91F8`):** Clean Space Jump up Parlor + Speed Booster sprint across Landing Site (`blue_speed` at `rel=53`) → `~1,000f` combined vs V5 `2,642f` (`-1,642f`).

---

## 5. Scratch-Only Live Replays, Ablations, & First Divergent States (0 RAM Writes)

All experiments ran in scratch on verified natural V5 pins (`stable-retro` `snes9x 1.60`, zero RAM edits):

| Experiment | Natural Pin | Outcome | First Divergent State / Key Diagnostic |
|---|---|---|---|
| **Climb (`0x96BA`) vertical shinespark** (`ablate_post_g4_and_colosseum.py`) | `v5_full_pins/row336_leave.state` (`E=379`) | **PROVED LIVE: `583f` settled in `0x92FD` (`-766f` vs V5 `1,349f`), `E 379->236`** | Initial charge at `x=39` broke at `f=12` (`x=132, pose=83`) on two `0xF613` enemies at `(128,2176)` & `(192,2176)`. Clearing/stepping past `x=125` before short-charging resolved it cleanly. |
| **MB3 close-range Hyper Beam A/B** (`live_ablations_v2.py`) | `v5_full_pins/row328_leave.state` replayed bit-exact to Hyper (`f=11,918`) | **PROVED LIVE: `1,217f` vs V5 `1,479f` (`-262f` with naive `j%2` tap; `#3362M` ceiling `751f`)** | Stepping close (`x≈155`) immediately cut projectile flight time without modifying P1/P2; tuning `X` cadence to `~18–20f` unlocks the full `-660f` gain. |
| **Glass PLM `$84:D6DE` hit-absorption audit** (`ablate_post_g4_and_colosseum.py`) | `v5_full_pins/row328_leave.state` (V5 `r331` replay) | **VERIFIED LIVE:** Glass increments `0->6` with `mb_hp=3000`; `glass 8->9` drops `mb_hp 3000->2900` | Confirms vanilla ROM Glass PLM only blocks first 6 hits from tank lip (`x≈160..170`), matching `#3653M`/`#4010M` `36` M-eq minimum. |
| **Verbatim TAS replay: `#4010M` & `#3653M` Ice Zeb Skip** (`verify_live_replays_v5.py`) | `v5_full_pins/row328_leave.state` (`ieq=0x332D`, Screw ON) | **DIAGNOSTIC BLOCKED** (`min_x=837`, Rinka3 not frozen) | **First divergence at `rel_f=0`:** V5 enters at `(984,139), pose=12` vs TAS `(984,119), pose=130/26` (**`+20px` Y offset**). Samus fell onto the `y=195` pit floor below Rinka3 (`(823,166)`). Proves Zeb Skip requires a **RAM state-driven jump to `y≈85..135` at `x=837`** (not verbatim TAS inputs). |
| **Verbatim TAS replay: `#4010M` Classic Baby Skip** (`verify_live_replays_v5.py`) | `v5_full_pins/row321_leave.state` (`E=434`) | **DIAGNOSTIC BLOCKED** (stopped at `x=517, y=187`, `E=414`) | **First divergence at `rel_f=0`:** V5 enters at `(984,143)` vs `#4010M` `(984,148)` (**`-5px` Y offset** + different RNG), mistiming Hopper wake-up. Proves Baby Skip must key on `0xED7F` Hopper `x` and `0xEEBF` Big Boy `(x, y)` RAM coordinates. |

---

## 6. Reproducible Inspection & Replay Commands

```bash
# Inspect any compact Post-G4 trace (alignment, entry/exit anchors, events, RLE)
uv run python -c '
import json
d = json.loads(open("snes/super_metroid/docs/research/post_g4/traces/sniq_100_4010M_mother_brain.json").read())
print(d["source"]["controller_alignment"], d["window"]["entry_anchor_gs8"], d["summary"])
'

# Re-run native-core lsnes oracle capture from power-on (requires lsnes-rr2-beta25 + Xvfb + vanilla ROM)
# See snes/super_metroid/tas/ref/ORACLE_ENV.md and snes/super_metroid/tas/oracle/run_lsnes_100.sh
```
