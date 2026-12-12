# Super Metroid V7 — Draygon (Row 210) & Space Jump Pickup (Row 211) Research Report

> **Scope & Provenance Rule:** This report strictly separates **Source-Backed Claims**, **Empirical ROM & Oracle Test Results**, and **Hypotheses / Future Work**. No TAS movie is claimed to have synced unless bit-exact sync was verified in a native emulator core; all local ROM measurements use unmodified vanilla Super Metroid `(JU) [!]` (`SHA-1: da957f0d63d14cb441d215462904c4fa8519c613`, `SHA-256: 12b77c4bc9c1832cee8881244659065ee1d84c70c3d29e6eaf92e6798cc2ca72`).

## 1. Natural V7 Entry State & Constraints

Baseline verified prefix: `recordings/speed_benchmarks/v7_post_kraid_hj_botwoon_r209_clean.{json,npz}` (commit baseline `8af8b2ee`, local `main` `45e7d43e`, independent audit SHA-256 `4225e5c69c80…`).

| Field | Natural V7 r209 Entry (`0xDA60`) | V5 Grapple-Skip r209 Entry (`0xDA60`) | Consequence |
|---|---:|---:|---|
| Power-on frame | **173,651f** (`-10:05.83` ahead of V5) | 210,001f | Prefix unchanged |
| Position / Pose / State | `(472, 139)`, `pose=12`, `gs=8` | `(472, 139)`, `pose=12`, `gs=8` | Identical entry tile |
| Energy | **250 / 399** (0 Reserve) | 59 / 399 | +191 HP margin (supports shinespark HP cost) |
| Ammo | **M=8/20, S=1/5, PB=3/5** | M=9/20, S=1/5, PB=3/5 | **Unchanged V5 Row 215 (Colosseum) spends 5 Missiles** on the red Energy Recharge door (`0xD81A -> 0xD9D4`), requiring **`M >= 5` on Draygon exit** |
| Equipped/Collected Items | **`0x3125`** (Varia, Morph, Gravity, **Hi-Jump**, Bombs, Speed) | `0x3125` | *Correction to prior note:* Hi-Jump (`0x0100`) **is** equipped; no Grapple (`0x4000`), no X-Ray (`0x8000`), no Space Jump (`0x0200`) |
| Equipped/Collected Beams | **`0x1007`** (Charge, Wave, Ice, Spazer) | `0x1007` | No Plasma (`0x0008`); charged belly shot = `300` dmg |
| Moonwalk (`$09E4`) | **`1` (ON)** | `0` (OFF) | Direct cause of first V5-vs-V7 divergence at `f=218` |
| RNG (`$05E5`) | `0x559C` | `0x948B` | Causes AI phase split at `f=1696` |
| Maridia Boss Bits (`$7E:D82C`) | `0x02` (Botwoon defeated) | `0x02` | Draygon bit `0x01` clear |

---

## 2. Source-Backed Claims (Community Wiki, TASVideos, YouTube, `sm-json-data`, Vanilla Disassembly)

### 2.1 External Speedrun & TAS Sources
- **Super Metroid Speedrunning Wiki (`wiki.supermetroid.run`, Draygon / Any% KPDR pages):**
  - Documents Draygon's 4-hitbox anatomy (vulnerable belly vs armored head/back/tail, belly touch nullification), Grapple electrocution, Charge/Missile belly fighting, **short-charge horizontal shinesparks** (150 dmg/frame, discovered by Saturn), and the high-level RTA **"Two with Blue"** strategy (1 swoop opener + 1 goop cycle + Blue Suit carry out of the room, documented in community tutorials including Mackemagi's guide).
- **YouTube Tutorials & Speedrun Commentary:**
  - *"Draygon 2 & 3 Tap Short Charge Tutorial"* (StuntCoyote) — short-charge runway positioning and tap rhythm on Draygon's flat arena floor.
  - *"How To Short Charge Draygon's Room | Super Metroid Tricks W/ Jaychalke"* (Episode 9) — input breakdown for horizontal short-charging in `0xDA60`.
  - *"Learn short charging shinesparks with the Super Metroid Practice Hack"* (idlechild) — visual short-charge timing windows.
  - *Access limitation (explicit):* Web search summaries and titles were retrieved via grounding redirect URLs, but direct YouTube video playback and verbatim transcripts are inaccessible in this headless environment. All exact physics, timings, and hitboxes below were therefore independently verified directly against vanilla ROM disassembly and live emulator execution rather than inferred from unavailable video transcripts.
- **TASVideos Publications & Reference Submissions (on disk under `snes/super_metroid/tas/ref/`):**
  - `sniq_any_3653M.lsmv` (`https://tasvideos.org/3653M`) — published Any% using Plasma + X-Ray Microwave (`7` hits).
  - `sniq_100_4010M.lsmv` (`https://tasvideos.org/4010M`) — 100% using X-Ray Microwave + fast Space Jump Room entry/pickup.
  - `sniq_low_3273M.lsmv` (`https://tasvideos.org/3273M`) — Low% (14% Charge+Speed, no Gravity/Grapple/Plasma/X-Ray) using mixed Supers/Missiles + Blue-Suit grab interrupt + diagonal shinespark kill.
  - `total_13pct_charge_speed.lsmv` (`https://tasvideos.org/UserFiles/Info/30904919119106655`) — 13% Charge+Speed using mixed Supers/Missiles + Blue-Suit + vertical shinespark kill.
  - `sniq_any_3362M.lsmv` (`https://tasvideos.org/3362M`) — prior Any% using ammo-underflow glitch (`M=65530, S=65532`) + Blue-Suit + horizontal shinespark (`y=349`).
- **Local `sm-json-data` (`snes/super_metroid/refs/sm-json-data/`):**
  - `enemies/bosses/main.json`: confirms Draygon `6,000` HP, invulnerability to uncharged beams/bombs/PBs/Screw/Speed-boost, `1x` to Charge/Missile/Super, `0.5x` (`150/f`) to Shinespark.
  - `region/maridia/inner-pink/Draygon's Room.json` & `Space Jump Room.json`: confirms room geometry and Space Jump pickup pedestal layout.

### 2.2 Version-Matched Vanilla ROM Disassembly (`roms/SuperMetroid.sfc`, `DA957F0D…`)
Verified directly by reading ROM banks `$A0`, `$A5`, `$B4`, `$84`, and `$7F`:
- **Enemy headers (`$A0:DE3F` body, `DE7F` eye, `DEBF` tail, `DEFF` arms) & Vulnerability Table (`$B4:F144`):**
  - Uncharged beam, Bombs, Power Bombs, Speed Booster, Screw Attack = `0x80` (immune).
  - Missile (`100`), Super (`300`), Charged Spazer+Wave+Ice (`300`), Pseudo Screw (`200`) = `0x82` (`1.0x`).
  - **Shinespark = `0x81` (`0.5x` of `300/f` = `150` dmg/frame)**. Bank `$A0:A497..A560` clears enemy & Samus invulnerability (`$A0:A546: STZ $18A8; STZ $18AA`), allowing multi-frame consecutive `150` dmg ticks with zero knockback while freezing Draygon's position in hitstun.
- **Extended Spritemap 4-Hitbox Priority (`$A5:AA95` facing left; `$A5:ABAB` facing right):**
  - **Box 0 (BELLY, checked FIRST):** `[-17,-16]..[+18,+30]` (facing left) / `[-18,-7]..[+18,+30]` (facing right) -> `touch = $804C` (**no-op RTL — nullifies shinespark AND contact damage!**), `shot = $95F0` (projectile-vulnerable; also adds `+8` to swoop speed `$7E:781E` up to `0xA0`).
  - **Box 1 (HEAD), Box 2 (TAIL), Box 3 (BACK):** `touch = $95EA` (`$A0:A497` shinespark vulnerable!), `shot = $8046` (projectile ricochet dink!).
    - Facing right (`body_R`): Head `[-10,-63]..[+62,-26]`, Back `[-62,-33]..[+15,-5]`, Tail `[-55,0]..[-21,+57]`.
    - Facing left (`body_L`): Head `[-59,-66]..[+3,-30]`, Back `[-28,-37]..[+61,-10]`, Tail `[+16,+1]..[+60,+53]`.
  - **Implication:** Because Samus's hitbox extends `±16px` vertically around `samus_y` and Box 0 is checked first, a horizontal shinespark must fly at **`samus_y ≈ dy - 38..41`** (`y ≈ 343` against `dy = 384`) so Samus's bottom edge (`343 + 16 = 359`) stays completely above Box 0 (`384 - 16 = 368`) while intersecting the full width of Head + Back (`13–14` frames = `1,950–2,100` dmg/spark).
- **Bank `$A5` AI State Machine (`$0FA8`):**
  - Fixed intro (`0x871B -> 0x878B`, `~1,474f`).
  - L→R swoop (`0x87F4 -> 0x88B1 -> 0x8922 -> 0x8951`) checks `$05E5 & 1` at end of ascent: `1` -> R→L swoop (`0x89B3`), `0` -> Goop R (`0x8C8E`).
  - R→L swoop (`0x89B3 -> 0x8A00 -> 0x8A50 -> 0x8A90`) checks `$05E5 & 1` at end of ascent: `1` -> L→R swoop (`0x87F4`), `0` -> Goop L (`0x8B0A`).
  - Goop (`0x8B0A/8B52/8BAE -> 0x8C33` left; `0x8C8E/8CD4/8D30 -> 0x8DB2` right): vertical cosine oscillation via `$A0:B0B2` indexed by `$7E:781A` (`+1/f`): `dy(ph) = 384 + round(32 * cos(ph * 2π / 256))`. Nonzero `$0A66` (stuck goop) jumps to `0x8E19` (dash) -> `0x8F1E/8FD6/90D4` (grab whip `-40`/150f); alternating D-pad sets `$0A64 & 2` (`~58f`) -> `0x9154` (straight vertical exit `dy -= 4` until `dy < 0`, then `0x87F4`).
  - Death (`0x9185 -> 0x9294 -> 0x92AB`): sets `$7E:D82C` bit 0 (~`630–650f` after `hp == 0`). *Empirical ROM note:* Draygon's death animation spawns baby Evirs, **not** Missile pickups; Goop orbs (`0x8E50`) are the sole in-room source of Missile/Super/Energy drops.
- **Bank `$84` Turret PLMs (`$DDC5` right, `$DCEA` left):**
  - Upper-left `(40, 184)` enters already broken (`inst ∈ {0xDD17, 0xDD1B, 0xDD1F, 0xDD23}`).
  - Intact turrets TR `(472, 248)`, BR `(472, 344)`, BL `(40, 296)` temporarily leave idle `0xDDC5`/`0xDCEA` when hit-flashing (`0xDDEC`/`0xDD11`) and only permanently enter the sparking loops `{0xDDF2, 0xDDF6, 0xDDFA, 0xDDFE}` (right) or `{0xDD17, 0xDD1B, 0xDD1F, 0xDD23}` (left) when destroyed.
- **Room Tilemap (`0xDA60`, 32×32 tiles):** Flat floor `y = 443` spans `x = 64..415` (Samus `x = 71..409` = `338px` uninterrupted runway; stutter short-charge requires `86f / 163px`, so at least one direction always has `>= 168px` runway from any floor coordinate). Left door ledge sits at `y = 395` (`x < 71`).

---

## 3. Strategy Compatibility Matrix for V7 Natural r209

We do **not** claim any strategy is universally fastest across all categories; we evaluate strictly against V7's natural r209 inventory (`0x3125` / `0x1007`, `E=250`, `M=8, S=1, PB=3`, `mw=1`, `M >= 5` exit requirement for unchanged V5 row 215):

| Strategy | Required Items / Glitches | V7 Compatible? | Measured / Expected Speed (r210) | Assessment |
|---|---|---:|---:|---|
| **X-Ray Microwave** (`#3653M`, `#4010M`) | Plasma + X-Ray | **No** (missing Plasma & X-Ray) | ~2,365f (TAS) | Ruled out — route change required |
| **Grapple Electrocution** (`V0`) | Grapple Beam | **No** (Grapple Skip route) | 4,411f (V0) | Ruled out — route change required |
| **Ammo Underflow + Blue Suit** (`#3362M`) | Underflow glitch (`M=65530`) | **No** (glitched route) | ~3,450f (TAS) | Ruled out — incompatible glitch; horizontal spark `y=349` validates our hitbox |
| **Low% Mixed Ammo + Blue Suit** (`#3273M`, `13%`) | Charge + Speed + ~8S/10M + TAS RNG | Partially (items yes; ammo/RNG no) | ~3,339–3,999f to boss bit (TAS) | V7 enters with only `1S` and needs `M>=5` on exit; Blue-Suit grab setup is brittle live |
| **Pure Charge Beam (`V5` style)** | Charge + Spazer + Wave + Ice | **Yes** (0 HP cost) | 6,876f (V5); live fallback survives 0-hit | Viable zero-HP-cost **fallback** (retained as low-HP fallback `E <= 75`) |
| **Reactive Horizontal Shinespark (`TR+BR+BL`, `M>=5` farm)** | Speed + Gravity + 1S + 6M | **Yes** | 5,570–7,069f (16/16 delays, `M=6`, `E=112–164`) | 100% reliable, high exit HP, but spends ~1,500–2,500f farming 4 Missiles from Goop |
| **Reactive Horizontal Shinespark (`TR+BL`, `M>=5` preserved)** | Speed + Gravity + 1S + 3M | **Yes — Selected** | **4,129–4,131f** (16/16 delays, `M=5`, `E=22–53`) | **Fastest reliable compatible live skill**: `-2,746f` (`-45.77s`) vs V5, even `-281f` faster than V0 Grapple, `0` deaths, `M=5` from frame 0 |

---

## 4. On-Disk TAS Movie Inventory & Oracle Provenance

All 20 cataloged reference movies (plus 7 Snes9x-to-BK2 conversions) in `snes/super_metroid/tas/ref/` were inventoried. Only movies replayed from power-on to verified completion/target in their authoring-family native core are marked **Synced**.

### 4.1 Verified Native-Core Oracle Captures (`lsnes rr2-beta25`, `bsnes v085 Compatibility core`, ROM SHA-256 `12b77c4bc9c1…`)

Input clock verified bit-exact against raw `.lsmv` `F`-lines: WRAM `$008B` (`B,Y,SEL,STA,U,D,L,R,A,X,Lsh,Rsh` MSB→LSB) latches with an exact **2-frame pipeline offset** (`lsmv[f-2]` appears in `$008B` on `on_frame` `f`), preserving all neutral (`0x0000`) holds. Machine-readable traces (full RLE input holds + structured state/AI/HP/RNG/resource event ledgers) are saved in [`traces/`](traces/):

| Movie File | TAS ID / Cat | Sync Proof | `0xDA60` Settle `f0` | Entry State (`E`, `M/S/PB`, `ieq/beq`) | Kill (`+f`) | Boss Bit (`+f`) | Strategy & Trace Artifact |
|---|---|---|---:|---|---:|---:|---|
| `sniq_low_3273M.lsmv` | `#3273M` Low% | **SYNCED** (167,797f → `0x91F8`) | `100,731` | `E=73`, `10/8/5`, `0x3005/0x1000` | `+2,519` | `+3,339` | Mixed ammo + Blue-Suit (`+1901f`) + diag spark (`pose=205`). [`sniq_low_3273M_draygon.json`](traces/sniq_low_3273M_draygon.json) |
| `total_13pct_charge_speed.lsmv` | `13%` Chg+Spd | **SYNCED** (182,797f → `0x91F8`) | `110,383` | `E=93`, `10/9/4`, `0x3005/0x1000` | `+2,897` | `+3,999` | Mixed ammo + Blue-Suit + vertical spark (`pose=203`). [`total_13pct_draygon.json`](traces/total_13pct_draygon.json) |
| `sniq_any_3653M.lsmv` | `#3653M` Any% | **SYNCED** (129,712f → `0x91F8`) | `89,497` | `E=224`, `13/1/1`, `0xB105/0x100B` | `+1,663` | `+2,338` | 7-hit X-Ray Microwave (`900×6+600`). [`sniq_any_3653M_draygon.json`](traces/sniq_any_3653M_draygon.json) |
| `sniq_100_4010M.lsmv` | `#4010M` 100% | **SYNCED** (through `0xD78F`, 172,907f) | `169,581` | `E=179`, `36/8/10`, `0xF12F/0x100B` | `+1,679` | `+2,292` | 7-hit Microwave + Space Jump (`0xD9AA` enter `+2365f`, pickup `+20f` from `gs=8`, `400f` fanfare). [`sniq_100_4010M_draygon.json`](traces/sniq_100_4010M_draygon.json) |
| `sniq_any_3362M.lsmv` | `#3362M` Any% | **SYNCED** (135,769f → `0x91F8`) | `67,445` | `E=40`, `3/8/9`, `0x1024/0x0002` | `+2,782` | `+3,392` | Underflow ammo + Blue-Suit + **horiz spark RIGHT `pose=201` at `y=349`** (`2,500->0` in 15f). [`sniq_any_3362M_draygon.json`](traces/sniq_any_3362M_draygon.json) |

### 4.2 Verified Local `stable-retro` `snes9x 1.60` Draygon Tapes
| Tape | Checkpoint | Sync Proof | Frames | Entry → Exit (`E`, `M/S/PB`) | Strategy & Trace Artifact |
|---|---|---|---:|---|---|
| `draygon_grappleless_exit_clean.npz` (V5) | `388db7b9…/row209_leave.state` | **SYNCED** (`0xD9AA`) | **6,876f** | `E 59→27 (min 27)`, `9/1/3→9/1/3` | 0 turrets broken; 20 Charge belly shots (`kill=5,869f`, 1 turret hit `-32` at `f=1577`). [`v5_grappleless_draygon.json`](traces/v5_grappleless_draygon.json) |
| `row210_draygon_clean.npz` (V0) | `row209_leave.state` | **SYNCED** (`0xD9AA`) | **4,411f** | `E 291→73 (min 73)`, `28/10/5` | Grapple electrocution (`f=3059..3283`, `256/8f`; incompatible with V7). [`v0_grapple_draygon.json`](traces/v0_grapple_draygon.json) |

### 4.3 Non-Draygon / Non-Synced On-Disk Movies & Explicit Blockers
- **Snes9x 1.43 `.smv` movies (and their converted `.bk2` copies)** — `saturn_rbo_2078M.smv` (168,143f), `namespoofer_low_speed_2220M.smv` (159,517f), `saturn_low_ice_2202M.smv` (153,428f), `taco_kriole_any_1368M.smv` (139,291f), `cpadolf_xray_1978M.smv` (77,107f): **Blocker:** authored on Snes9x 1.43 (`ver=1`); no Snes9x 1.43 oracle binary is installed on this host, and replaying 1.43 input logs under `stable-retro` `snes9x 1.60` desyncs due to core timing/lag-frame drift (per `tas/ref/ORACLE_ENV.md`).
- **BizHawk `.bk2`/`.bkm` movies** — `sniq_100p.bk2` (222,789f, BSNES 1.11.6; already captured via identical authoring-core `sniq_100_4010M.lsmv`), `nymx_ed_100map_5110S.bk2` (zip-wrapped legacy BizHawk 1.7.0 `.bkm`), `moozooh_smtc4.bk2` (5,384f, non-vanilla Map Rando): **Blocker:** Linux BizHawk `libsnes` core segfaults headless (`ORACLE_ENV.md`), and `moozooh_smtc4` is non-vanilla.
- **No-Draygon / Wrong-ROM `.lsmv`/`.smv` files** — `cpadolf_gt_2558M.lsmv` (53,661f, GT ACE skips Draygon), `sniq_geg_3768M.lsmv` (24,192f, GEG skips Draygon), `sniq_geg_5238M.lsmv` (18,640f, PAL ROM SHA `640acb63…` + GEG), `sniq_any_wip.lsmv` (55,037f, stops pre-Maridia), `nymx_sniq_sporespawn_4481S.lsmv` (33,342f, Spore Spawn only), `hero_bubbleroom.smv` (406f), `hero_kraid_entry.smv` (421f).

---

## 5. Readable Maneuver Ledgers & V5-vs-V7 First Consequential Divergence

### 5.1 Closest Compatible TAS Ledger — `sniq_low_3273M.lsmv` (`#3273M`, Charge + Speed only)
1. **Intro (`+0..+1474f`):** Drops to arena floor (`(224,443)` at `+242f`), avoids turrets via precise movement without spending ammo (retaining `M=10, S=8`), positions at `(270,448)` crouched for first swoop.
2. **Swoop #1 Burst (`+1476..+1630f`, `0x88B1 -> 0x8951`):** Fires 1 Charge (`60`, un-upgraded beam) + 5 Supers (`1,500`) + 5 Missiles (`500`) into Draygon's belly during a single swoop (`6,000 -> 3,940` HP).
3. **Goop R + Blue-Suit Grab Interrupt (`+1726..+1963f`, `0x8CD4 -> 0x8D30 -> 0x8E19 -> 0x8F1E -> 0x9154`):** Deals `500` more belly damage (`3,940 -> 3,440`) while farming goop drops (`E 73->93`, `M 5->7`, `S 2->3`); at `+1901f` triggers shinespark windup (`pose=200`, `sc=4`) **2 frames before grab (`+1903f`, `0x8F1E`)**, locking permanent **Blue Suit (`$0B3F = 4`)** after D-pad mashing out (`+1963f`).
4. **Swoop #2 + Goop R Farm (`+2057..+2452f`):** Uses Blue Suit + ammo farmed from goop (`2,100` more dmg -> `1,340` HP, `E -> 173`, `M -> 9`).
5. **Diagonal Shinespark Finisher (`+2511..+2519f`, `0x9154`):** Launches diagonal up-right spark (`pose=205`) into ascending Draygon (`(336,183)`), dealing **`150×8 + 140 = 1,340` dmg in 9 consecutive frames** (`+2519f` kill, `+3339f` boss bit, exit `E=191, M=9, S=3`, `0` contact hits).
- **Why not copy directly into V7?** V7 enters with only `1 Super` (not `8`), has Gravity + Spazer + Wave + Ice (enabling fast stutter short-charges on the flat floor without needing a frame-precise Blue-Suit grab interrupt), and must tolerate natural RNG rather than manipulating `$05E5`.

### 5.2 Space Jump Room Reference Ledger — `sniq_100_4010M.lsmv` (`0xD9AA`)
- Enters `0xD9AA` at `f=171,946`, door transition completes (`gs=8`) at `+123f` (`xy=(216,150)`), crosses the pit and touches the Space Jump orb at `(76,123)` (`ieq |= 0x0200`) in **`+20f`**, waits **`400f`** of fixed item fanfare lock, and exits east at `+616f`.
- Our reactive `maridia.space_jump_pickup` fires a `2f LEFT+X` Wave beam shot on entry to crack the Chozo orb PLM (`0xEF6F` at `(72,136)`), jumps cleanly over the pit onto the pedestal, detects `$09A2/$09A4 & 0x0200`, waits out the `~404f` fanfare until `RIGHT` moves Samus (**`464f`** total vs V5's `794f`, saving **`330f / 5.50s`**), and hands off seamlessly to `maridia.space_jump_room_exit`.

### 5.3 Exact V5-vs-V7 First Consequential Divergence (`traces/v5_vs_v7_divergence.json`)
Replaying V5's verified `draygon_grappleless_exit_clean.npz` verbatim from natural V7 r209 (`v7_post_kraid_hj_botwoon_r209_clean.state`) isolates the exact causal chain:
1. **`f=218` — First Pos/Pose Divergence:** V5 input `[B, RIGHT, X]` while facing left turns Samus right (`pose=38`) under V5's `moonwalk=0`, but **moonwalks backwards (`pose=73`)** under V7's `moonwalk=1`.
2. **`f=498` — First Turret Hit:** Offset 74px left (`x=136` vs V5 `210`), Samus eats a turret shot (`E 250 -> 218`).
3. **`f=1533` — First Missed Boss Shot:** Offset +102px right (`x=286` vs V5 `184`), V5's first charged belly shot (`6000 -> 5700`) whiffs in V7 (`bhp=6000`).
4. **`f=1696` — First AI Phase Divergence:** Different entry RNG (`0x559C` vs `0x948B`) sends V5 into Goop R (`0x8C8E`) while V7 enters R→L swoop (`0x89B3`).
5. **`f=2200` — V7 Death:** Samus dies at `bhp=5000` (`pose=84`, `0x8BAE`), proving why static retiming fails and why a **RAM state-driven, moonwalk-aware controller** is required.

---

## 6. Empirical ROM Test Results, Ablations, & State Triggers

### 6.1 Derived RAM State Triggers (No Fixed Movie Timestamps)
- **Turret breakage:** Read PLM list (`snapshot_plms`) and check `inst not in {0xDD17..0xDD23}` (left) / `{0xDDF2..0xDDFE}` (right) — immune to hit-flash false positives (`0xDDEC`/`0xDD11`).
- **Lag-proof horizontal shinespark launch (`_launch_horizontal_spark`):** Goop causes 30fps lag frames that swallow 1-frame `UP`/`A` taps. State-driven guards hold `UP` until `movement_type != 3`, hold `A` until `pose in SPARK_POSES`, hold `spark_dir + A` until `pose in (201, 202)`, then cruise neutral so Samus never re-jumps on wall crash.
- **Moonwalk-safe spin-jump & rising-edge morph/unmorph:** Turn toward `spark_dir` without `B` before running (`movement_type == 1`), then spin-jump; alternate 2f `DOWN`/2f neutral until `pose in _MORPH_POSES and samus_y >= 453` (and 2f `UP`/2f neutral until fully upright `y <= 443`).
- **Phase-away short-charge direction (`choose_short_charge_direction`):** During `0x8951` (L→R asc), next phase always comes from the right -> charge `LEFT`; during `0x8A90` (R→L asc), next phase always comes from the left -> charge `RIGHT`. Abort & morph-dodge if a swoop closes `< 125px` during charge.
- **Delay-invariant intro RAM timer (`$0FA4`):** Draygon's intro counter `$0FA4` starts at `0x0011` (`17`) on room settle, transitions `0x871B -> 0x878B` at `0x0101` (`257`), and launches `0x87F4 -> 0x88B1` at `0x05D2` (`1490`). Keying turret deadlines and intro short-charge start (`$0FA4 >= intro_spark_frame + 16 = 1381`) on `$0FA4` instead of elapsed skill frames eliminated a late-charge bug observed on entry delays `20..40f` (where wall-clock timing collided with BR turret shots mid-charge and missed Spark #1, causing 7/16 failures in the first draft), bringing production robustness to **16/16** with **±1 frame** room-clock invariance (`delay + frames = 4,129..4,131f`).
- **Turret-shot avoidance & BL muzzle clearance:** Waiting for BL's muzzle shot (`x < 130, 270 <= y <= 375`) to clear before jumping to shoot BL removes a `-32 HP` hit across all 16 delays (`d=0` exit `E` rises from `53` to **`85/399`**); hopping over incoming BR turret shots in intro wait, goop pop, Charge fallback, and post-kill death wait prevents chip deaths.
- **Zero-HP Charge Beam fallback:** Automatically engages whenever `health <= 75`, dodging BR turret shots and harvesting safe floating `0xF337` energy drops between swoops, guaranteeing survival even on unexpected damage spikes.

### 6.2 Empirical Ablations (Private Diagnostic Forks on Natural V7 r209)

**A. Turret Weapon Vulnerability (live ROM test):**
- Charged Spazer+Wave+Ice Beam (4 direct hits on BR): **0 effect** (`BR` intact).
- Power Bombs (2 blasts at `x=405` and `x=110`, `PB 3->1`): **0 effect** (`TR/BR/BL` all intact).
- Confirmed breaking weapons: **1 Super (`TR` on drop)** or **3 Missiles (`BR`/`BL` jump-shots)**.

**B. Horizontal Shinespark `target_y` Ablation (Spark #1 on `0x88B1` L→R swoop, `dy=378..384`):**

| `target_y` | Actual `spark_y` | Damage (Hits × 150) | Energy Cost | End `xy` | Interpretation |
|---:|---:|---:|---:|---|---|
| 335 | 335 | 1,950 (13) | 41 | `(97, 414)` | Lands on left door ledge (+20f recovery penalty) |
| **340** | **339** | **2,100 (14)** | 37 | `(97, 417)` | Peak single-spark damage, but left-ledge landing misses immediate Spark #2 ascent window |
| **345** | **343** | **1,950 (13)** | **34** | **`(71, 443)`** | **Selected sweetspot:** clears Box 0 belly, lands directly on flat floor 20f faster, chains Spark #2/#3 |
| 352 | 351 | 1,800 (12) | 34 | `(71, 443)` | Grazing top edge of Box 0 |
| 355 | 355 | **1,050 (7)** | 34 | `(71, 443)` | **Belly nullification cliff:** `sy+16 = 371` overlaps Box 0 (`dy-7 = 371`), halving damage |

**C. Turret-Clear Ablation & Missile Budget (`0..40f` Entry Delays):**

| Turret Mode | Ammo Spent | Intro Exit `M` | Pass Rate (`0..40f`) | Pass w/ `M>=5` | Settled `0xD9AA` Range | Exit `E` Range | Finding |
|---|---|---:|---:|---:|---:|---:|---|
| `TR+BR` (leave `BL`) | `1S + 3M` | `5` | `0/7` | `0/7` | — | `0` | **BL turret is decisive:** disrupts left-floor short-charge |
| `TR+BR+BL` (`M>=0` local) | `1S + 6M` | `2` | `16/16` | `0/16` | `4,488..4,800f` | `112..144` | Fast & safe, but exits with `M=2..4` (breaks V5 r215) |
| `TR+BR+BL` (`M>=5` farm) | `1S + 6M` | `2` | `16/16` | `16/16` | `5,570..7,069f` | `112..164` | Safe & `M=6`, but spends `1,500–2,500f` farming Goop |
| **`TR+BL` (`M>=5` preserved, `$0FA4` RAM-timed, Spark #4 finisher)** | **`1S + 3M`** | **`5`** | **`16/16`** | **`16/16`** | **`4,089..4,130f` (`4,129..4,131f` room)** | **`53..85` (13/16 at `85`)** | **Selected production skill:** beats V5 by **`2,746f`**, beats V0 Grapple by **`281f`**, `M=5` from frame 0 |

**D. Intro Short-Charge Timing Perturbation (`intro_spark_frame` around `1365`, `d=0`):**
- `1335`: PASS (`7,565f`, `E=12`, `M=5`, 5 sparks).
- `1345..1385` (**40-frame plateau**): PASS (`4,130..4,131f`, `E=22..54`, `M=5`, 4 sparks).
- `1395..1410`: FAIL (86f charge completes after `0x88B1` begins at `f=1475`).
- Nominal `1365` sits centered in the 50-frame pass plateau (`1335..1385`).

---

## 7. Verified Power-On Proof, Equivalent-Boundary Comparison, & Downstream Frontier

All runs below execute on unmodified vanilla ROM `roms/SuperMetroid.sfc` (SHA-1 `da957f0d63d14cb441d215462904c4fa8519c613`, SHA-256 `12b77c4bc9c1832cee8881244659065ee1d84c70c3d29e6eaf92e6798cc2ca72`) from unchanged natural V7 prefix `v7_post_kraid_hj_botwoon_r209_clean.{json,npz}` (`173,651f`, audit SHA `4225e5c69c80…`, `0xDA60 (472,139)`, `E=250/399, M=8, S=1, PB=3`), with **`0` state loads, `0` RAM writes, `0` deaths, and `0` skill rollout restores**.

### 7.1 Local Proof — Rows 210–211 (Draygon Defeat + Space Jump Pickup)

- **Artifact stem (gitignored):** `snes/super_metroid/recordings/speed_benchmarks/v7_post_kraid_hj_draygon_r211_clean.{json,npz}`
- **Skills promoted:** `maridia.draygon_clean` (`combat/draygon.py:play_draygon_clean_fight_and_exit` via `routes/kpdr/maridia/post_draygon.py:play_draygon_clean_room`, row 210) and `maridia.space_jump_pickup` (`routes/kpdr/maridia/post_draygon.py:play_space_jump_pickup`, row 211), registered in `splice/route_policy.py` and wired into `policies/route_profiles/v7_early_supers.json`.
- **Power-on `splice policy build` + `splice chain --replay` (`v7_post_kraid_hj_draygon_r211_replay.log`):**
  - `total_frames = 178,245f`, `rooms_cleared = 141`, `last_row = 211`, `accepted = true`, `stopped = null`.
  - `all_planned_crossings_match = true`, `transition_timeline_matches = true`, `observed_transition_count = 171`, `state_loads = 0`, `ram_writes = 0`, `deaths = 0`, `rom_vanilla = true`.
  - `policy_coverage` (`button_diff`): **controller `42.2%`** (`75,300f`, up from `40.7%` at r209), `searched_buttons 35.6%`, `human_verbatim 22.2%`.
  - Final state: settled `0xD9AA` `(86, 155)`, `game_state = 8`, `E = 85/399`, `M = 5/20`, `S = 0/5`, `PB = 3/5`, `equipped_items = collected_items = 0x3325` (**Space Jump `0x0200` collected & equipped**), `beams = 0x1007`, `boss_bits[4] = 3` (Botwoon + Draygon).
- **Independent zero-harness audit (`audit_master_tape.py`, `v7_post_kraid_hj_draygon_r211_audit.log`):**
  - **`RESULT PASS`** over all `178,245` frames from power-on.
  - Exact emulator snapshot SHA-256 match: **`84c4327c2fea6d8ef6e20ebf980a9161efa850369c5093ecdc70760620790ee0`**.
- **Natural Entry-Delay Robustness (`0..40f`, 16 delays, `v7_post_kraid_hj_draygon_robustness.json`):**
  - **16/16 PASSED** through `r210 -> r211 -> r212 -> r213 -> r214` (`0xD72A` Colosseum entry):
  - `r210`: `4,089..4,130f` skill frames (**`4,129..4,131f`** room frames including delay — `±1f` invariance!), 4 horizontal shinesparks `(1950, 1800, 1950, 300)` on all 16/16, `min_E = exit_E = 53..85` (13/16 at `85`, 3/16 at `53`), `M = 5`, `S = 0`, `PB = 3` on all 16/16.
  - `r211`: **`464f`** exact on 16/16 (`items = 0x3325`).
  - `r212..214`: `253 + 447..448 + 413f` on all 16/16.

### 7.2 Equivalent-Boundary Comparison vs V5 Clean Grapple Skip (`master_tape_grapple_skip_v5_clean`)

| Boundary / Segment | V5 Clean Baseline | V7 Clean Reactive (`maridia.draygon_clean` + `space_jump_pickup`) | Delta (V7 vs V5) |
|---|---:|---:|---:|
| Predecessor leave (`r209`, settled `0xDA60 (472,139)`) | `210,001f`, `E=59`, `M=9, S=1, PB=3` | `173,651f`, `E=250`, `M=8, S=1, PB=3` | `-36,350f (-10:05.83)`, `+191 HP` |
| **Row 210 (`Draygon`, `0xDA60 -> 0xD9AA`)** | **`6,876f`** (`override`, 20 Charge shots) | **`4,130f`** (`room-controller`, 4 sparks, `0` restores) | **`-2,746f (-45.77s)`** |
| Row 210 min HP / exit HP / ammo | `min=27`, `exit=27`, `M=9, S=1` | **`min=85`**, **`exit=85`**, `M=5, S=0, PB=3` | **`+58 HP` min & exit**, `-4 M, -1 S` |
| **Row 211 (`Space Jump pickup`, `0xD9AA`)** | **`794f`** (`tape+idle:0`), `E=27` | **`464f`** (`room-controller`), `E=85`, `items=0x3325` | **`-330f (-5.50s)`**, `+58 HP` |
| **Rows 210–211 combined (Local Scope)** | **`7,670f`** | **`4,594f`** | **`-3,076f (-51.27s)`** |
| **Cumulative Power-On through Row 211 (Local Proof)** | **`217,671f`** | **`178,245f`** | **`-39,426f (-10:57.10)`** |

*(Reference comparison: V0 Grapple electrocution `v0_grapple_draygon.json` takes `4,411f` with `E 291->73` and requires Grapple Beam; our Grapple-less V7 skill is **`281f` (`4.68s`) faster** AND finishes `+12 HP` healthier without Grapple.)*

### 7.3 Downstream Frontier Check — Unchanged Successor Rows 212–218 (Reported Separately)

To verify compatibility with unchanged downstream rooms, a separate frontier tape was built with the exact same two V7 rules (`--only draygon_r210 --only space_jump_pickup_r211 --through-row 218`) and verified from power-on:

- **Frontier stem (gitignored):** `snes/super_metroid/recordings/speed_benchmarks/v7_post_kraid_hj_draygon_r218_clean.{json,npz}`
- **Power-on `splice policy build` + `splice chain --replay` (`v7_post_kraid_hj_draygon_r218_replay.log`):**
  - **`185,930f`** (`rooms_cleared = 148`, `last_row = 218`, `accepted = true`, `all_planned_crossings_match = true`, `transition_timeline_matches = true`, `observed_transition_count = 182`, `0` loads / RAM writes / deaths, controller `41.4%`).
- **Independent zero-harness audit (`v7_post_kraid_hj_draygon_r218_audit.log`):**
  - **`RESULT PASS`** over all `185,930` frames; exact snapshot SHA-256 match **`2ec28494890019fe84b5366e7981f592e455b4abd2e11681a7a6008e4102b5ed`**.
  - Final state: settled Butterfly Room `0xD5EC (216, 139)`, `E = 258/399`, `M = 0/20`, `S = 1/5`, `PB = 3/5`, `items = 0x3325`.

| Row | Room Crossing | Method (Unchanged) | V5 Frames | V7 Frontier Frames | Delta | Exit `E` |
|---:|---|---|---:|---:|---:|---:|
| 212 | `0xD9AA -> 0xDA60` Space Jump Room Exit | `room-controller` (`maridia.space_jump_room_exit`) | 258 | 253 | `-5f` | 85 |
| 213 | `0xDA60 -> 0xD78F` Draygon Room Exit | `room-controller` (`maridia.draygon_room_exit`) | 447 | 447 | `0f` | 85 |
| 214 | `0xD78F -> 0xD72A` Precious Room Ascent | `room-controller` (`maridia.precious_space_jump`) | 413 | 413 | `0f` | 85 |
| 215 | `0xD72A -> 0xD913` Colosseum (+ Energy Recharge) | `saved+idle:1` (V5 rejoin; spends `5 M`) | 3,346 | 3,346 | `0f` | 333 |
| 216 | `0xD913 -> 0xDA2B` Halfie Return Drop | `room-controller` (`maridia.halfie_return_drop`) | 323 | 324 | `+1f` | 333 |
| 217 | `0xDA2B -> 0xD9FE` East Cactus Alley | `saved+idle:1` (V5 rejoin; `+1 S`) | 2,600 | 2,601 | `+1f` | 258 |
| 218 | `0xD9FE -> 0xD5EC` West Cactus Drop → Butterfly | `room-controller` (`maridia.west_cactus_drop`) | 301 | 301 | `0f` | 258 |
| **Total r212–218** | **Downstream Frontier (unchanged)** | **5 live Skills + 2 V5 rejoins** | **7,688** | **7,685** | **`-3f`** | **258** |
| **Cumulative r1–218** | **Power-on → Butterfly Room (`0xD5EC`)** | **Full Clean chain** | **225,359** | **185,930** | **`-39,429f (-10:57.15)`** | **258** |

### 7.4 Reproducible Verification Commands

```bash
export QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy PYGLET_HEADLESS=1

# Unit tests (no ROM required)
uv run pytest snes/super_metroid/tests/test_draygon_combat.py -q

# Local proof build (rows 1–211) + chain replay + independent vanilla ROM audit
uv run python -m super_metroid.splice policy build v7_early_supers \
  --only draygon_r210 --only space_jump_pickup_r211 \
  --prefix-stem snes/super_metroid/recordings/speed_benchmarks/v7_post_kraid_hj_botwoon_r209_clean \
  --source-stem snes/super_metroid/recordings/speed_benchmarks/master_tape_grapple_skip_v5_clean \
  --through-row 211 \
  --stem snes/super_metroid/recordings/speed_benchmarks/v7_post_kraid_hj_draygon_r211_clean
uv run python -m super_metroid.splice chain --replay \
  --stem snes/super_metroid/recordings/speed_benchmarks/v7_post_kraid_hj_draygon_r211_clean
uv run python snes/super_metroid/scripts/tools/audit_master_tape.py \
  --stem speed_benchmarks/v7_post_kraid_hj_draygon_r211_clean

# Downstream frontier build (rows 1–218) + independent audit
uv run python -m super_metroid.splice policy build v7_early_supers \
  --only draygon_r210 --only space_jump_pickup_r211 \
  --prefix-stem snes/super_metroid/recordings/speed_benchmarks/v7_post_kraid_hj_botwoon_r209_clean \
  --source-stem snes/super_metroid/recordings/speed_benchmarks/master_tape_grapple_skip_v5_clean \
  --through-row 218 \
  --stem snes/super_metroid/recordings/speed_benchmarks/v7_post_kraid_hj_draygon_r218_clean
uv run python snes/super_metroid/scripts/tools/audit_master_tape.py \
  --stem speed_benchmarks/v7_post_kraid_hj_draygon_r218_clean
```

---

## 8. Hypotheses & Future Optimizations (Unproven / Not Yet Production)

1. **Pure 3-Spark Kill (`~3,650f`, saving another `~480f` & `+40 HP`):** Landing one `300`-dmg charged belly shot during a waiting window before Spark #3 (or slightly tuning Spark #2 timing to deal `1,950` instead of `1,800` + Spark #1 `2,100`) would kill Draygon on Spark #3 at `f=2,828`, avoiding Spark #4's `0x9185` dying-hitbox touch (`-40` HP) and reaching `0xD9AA` around `~3,650–3,700f` with `E≈112` and `M=5`.
2. **Colosseum Direct Skill (Row 215):** Unchanged V5 Row 215 takes `3,346f` and spends `5` Missiles detouring to the Maridia Energy Recharge Room because V5 left Draygon at `E=27`. A future live Colosseum skill skipping that detour would remove the `M>=5` constraint AND save `~2,000+` frames on Row 215.
3. **Blue-Suit Carry Out of Draygon:** Intentionally triggering Draygon's grab 1–2 frames into shinespark windup (`pose=200 -> 0x8F1E`, as in `#3273M`) could theoretically carry Blue Suit through Space Jump Room and Precious Room, but requires tight grab-alignment research and is not needed to beat V5 by >51 seconds on rows 210–211.
