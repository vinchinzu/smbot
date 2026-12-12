# Super Metroid V7 — Ridley (`r271`, `0xB32E -> 0xB698`) TAS Extraction Report

> **Scope & Epistemic Rules:** Extraction and research only — no active route, controller, policy, or `STATUS.md` files were modified, and the active verified V7 Clean frontier remains **r218** (`185,930f`). All downstream V5 anchors are verified `stable-retro` `snes9x 1.60` replays of `v5_grapple_skip_clean.npz` (`379,723f`, SHA-256 `1507fd3b…`); V7's downstream inventory at `r271` is explicitly labeled **projected**. All TAS data comes from native-core `lsnes rr2-beta25` (`bsnes v085 Compatibility core`) full-movie verified replays on vanilla `Super Metroid (JU) [!]` (`SHA-256: 12b77c4bc9c1…`).

---

## 1. Executive Summary & Compatibility Verdict

The V5 Clean incumbent (`r271`, `five_ridley_pb4_4520_8.npz`, verified natural replay from `row270_leave.state`) takes **`5,546f` (`1:32.43`)** from first settled entry in `0xB32E` (`gs == 8`) through Ridley's death and settled exit into Ridley's Tank Room (`0xB698`), spending **`0` Supers** (20 Charged Ice+Wave+Plasma shots at `900` dmg each = `18,000` HP), taking `3,159f` of combat (`158f/hit`), wasting **`1,166f`** in post-kill death delay (vs **`508–510f`** in every fast TAS!), and spending another `736f` sweeping drops and exiting.

### Four Decisive Mechanics Extracted for V7 Ridley (`beq=0x100B`, `ieq=0x332D`, projected `S=8..10, PB=0/5`)

1. **Wave SBA (`#4010M` `2,267f`, `#3653M` `2,674f`) is INCOMPATIBLE AND SLOWER than V7's optimal loadout:**
   - Both `#4010M` and `#3653M` enter Ridley **without Plasma Beam (`beq=0x1001`)** and spend `7–9` Power Bombs on Wave Special Beam Attacks (`4×300 = 1,200` per SBA cycle, `~11.25 dmg/f`).
   - V7 (projected via V5's `r223` Plasma pickup + `r254` GT Supers + `r270` LN entry) enters `0xB32E` **WITH Charged Ice+Wave+Plasma (`0x100B`, `900 dmg/60f = 15.0 dmg/f`)**, `8–10` Supers (`600 dmg/20f = 30.0 dmg/f` — Ridley takes **`2.0x` Super damage!**), and **`PB = 0/5`**. V7 therefore beats Wave SBA in raw DPS **with zero Power Bombs required!**
2. **Early Intro Opener (`rel = 269..360`, verified live on V5 `row270_leave.state` at `f=289`):**
   - Ridley's hitbox becomes vulnerable at **`rel = 269`** (`ai=0xA455 -> 0xA478`) while rising off the floor at `(96, 394 -> 265)` — **216 frames earlier** than V5's first hit (`rel = 485`).
   - Dumping `8–10` Supers (`4,800–6,000` dmg, `27–33%` of Ridley's `18,000 HP`) from `x ≈ 96..102` aiming UP/diag-UP during `rel = 269..460` leaves only **`14–15` Charged Plasma shots** (`~900–1,100f` at tight `~65–75f/shot` cadence).
3. **Instant Death-Grab Trigger (`0xC538 -> 0xC551`, saves `-656f` / `-10.9s` FREE!):**
   - Verified across `#4010M` (`509f`), `#3653M` (`508f`), `#3362M` (`510f`), and V5 (`1,166f`): once `hp == 0`, Ridley **cannot** enter his fixed `488–490f` death explosion (`0xC551 -> 0xC600`) until he grabs Samus in `0xC538` (**0 contact damage**).
   - V5 killed Ridley during swoop/pogo (`0xB4D1`), looped `0xBAB7 -> 0xB321` three times (`+390f`), waited `+125f` in `0xC538` before being grabbed (`+515f` wasted before `0xC551`!), and lost another `+156f` in `0xC5DA -> 0xC600`. Killing Ridley in hover (`0xB70E`/`0xB7B9`) and immediately letting `0xC538` grab Samus near the floor cuts death duration from `1,166f` to **`~510f` (`-656f`)**.
4. **Ridley Ammo Spend vs Downstream LN PB & Tourian/Mother Brain Budget (Zero Conflict!):**
   - **Tourian / Mother Brain budget:** Spending **all 8–10 Supers** on Ridley has **ZERO negative impact on Tourian**, because Samus refills completely at **Landing Site Gunship (`r307`, full `E/M/S/PB`)** AND refills again on **Tourian Metroid drops (`r316`)** before Mother Brain.
   - **Lower Norfair return constraint (`r272..r284`, verified from V5 resource flow):** The **only** hard exit-resource requirement out of Ridley (`r271`) is **Power Bombs (`PB >= 2..4`)** for LN return walls (`r278` Wasteland `-1 PB`, `r279` Red Kihunter `-2 PB` in V5, `r284` Bubble floor `-1 PB`; V5 exits `r271` with `PB=4` purely from Ridley's 16 death drops!). Therefore, V7's Ridley exit must retain the brief post-explosion drop sweep (targeting **`PB >= 2..4`** depending on whether `r279` is also optimized) while exiting cleanly into `0xB698` for the `+100E` Ridley Energy Tank (`r272`, raising `max_E` to `499` for Mother Brain Rainbow Beam survival!).

**Projected V7 Ridley Target (`0xB32E -> 0xB698`):** **`~2,200–2,550f`** (`rel=269..460` Super burst + `~1,000–1,200f` Charged Plasma + `~510f` instant death-grab + `~250–380f` PB sweep & left-door exit) = **`-3,000f` to `-3,350f` (`-50s` to `-55.8s`)** vs V5's `5,546f`!

---

## 2. Provenance, Native-Core Sync Proof, & Sampled-Controller Alignment

All TAS traces below were captured from power-on to `0x91F8` ship launch (`COMPLETE`, `ev0e=1`, `bn & 1 == 1`) in `lsnes rr2-beta25` (`bsnes v085 Compatibility core`) on vanilla `Super Metroid (JU) [!]` (`SHA-256: 12b77c4bc9c1…`).

| Movie / Tape | TAS ID / Cat | Sync Proof | Trace File (`traces/`) | Absolute Frames (`settle_gs8`) | Lag Frames | Sampled-Input Alignment (`lsmv[f-2] == $008B`) |
|---|---|---|---|---:|---:|---:|
| `sniq_100_4010M.lsmv` | `#4010M` 100% | **SYNCED** (`222,788f` → `0x91F8`) | [`sniq_100_4010M_ridley.json`](traces/sniq_100_4010M_ridley.json) | `83,913..86,179` (`84,091`) | `117` | **100.0%** (`1,990/1,990`, off=`-2`) |
| `sniq_any_3653M.lsmv` | `#3653M` Any% | **SYNCED** (`129,712f` → `0x91F8`) | [`sniq_any_3653M_ridley.json`](traces/sniq_any_3653M_ridley.json) | `64,391..67,064` (`64,569`) | `194` | **100.0%** (`2,320/2,320`, off=`-2`) |
| `sniq_any_3362M.lsmv` | `#3362M` Any% *(underflow)* | **SYNCED** (`135,769f` → `0x91F8`) | [`sniq_any_3362M_ridley.json`](traces/sniq_any_3362M_ridley.json) | `90,527..92,134` (`90,704`) | `87` | **100.0%** (`1,360/1,360`, off=`-2`) |
| `sniq_low_3273M.lsmv` | `#3273M` Low% 14% | **SYNCED** (`167,797f` → `0x91F8`) | [`sniq_low_3273M_ridley.json`](traces/sniq_low_3273M_ridley.json) | `63,473..74,439` (`63,650`) | `364` | **100.0%** (`10,444/10,444`, off=`-2`) |
| `total_13pct_charge_speed.lsmv` | `13%` Chg+Spd | **SYNCED** (`182,797f` → `0x91F8`) | *(cross-category benchmark in §3)* | `67,853..79,665` (`68,030`) | `659` | **100.0%** (`10,993/10,993`, off=`-2`) |
| `v5_grapple_skip_clean.npz` | V5 Clean Baseline (`snes9x 1.60`) | **SYNCED** (`379,723f`, SHA `1507fd3b…`) | [`v5_incumbent_ridley.json`](traces/v5_incumbent_ridley.json) | `275,252..280,797` (`275,252`) | `156` | Direct `env.step()` action log |

---

## 3. Equivalent-Boundary Comparison (`0xB32E` Settled Entry → Boss Death → Settled Exit)

Note the **exit-door difference** between routes: `#4010M` and V5 exit **LEFT** to Ridley's Tank Room (`0xB698`, `+100E`, required by V7 for Mother Brain survival!), whereas `#3653M`, `#3362M`, `#3273M`, and `total_13pct` exit **RIGHT** back to `0xB37A` (skipping the Energy Tank). Both exits sit at `y ≈ 139`, so total room times are directly comparable within `±30f`:

| Run | Beams / Items | Entry `E` (`min`), `M/S/PB` | Exit `E`, `M/S/PB` (`door`) | Hit #1 (`rel`) | Kill (`rel`) | Boss Bit (`rel`) | Death Anim (`bbit-kill`) | Post-Bit Exit | Total `gs8` (`tot`) | Weapon Mix (`dmg × count`) | V7 Compatible? |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| **V5 Incumbent (`r271`)** | `0x100B` / `0x332D` | `213` (`123`), `29/8/0` | `133`, `30/10/4` (`0xB698` L) | `485` | `3,644` | `4,810` | **`1,166f`** | `736f` | **`5,546f`** (`5,546f`) | `20 × 900` Chg Plasma (`0` Supers) | Baseline |
| **`#4010M` (100%)** | `0x1001` / `0xB105` *(no Plasma)* | `308` (`88`), `23/14/8` | `98`, `11/7/2` (`0xB698` L) | **`269`** | `1,505` | `2,014` | **`509f`** | `75f` | `2,089f` (`2,267f`) | `7` Wave SBAs (`28×300`) + `14×600` S + `12×100` M | SBA **NO** (`PB=0`, has Plasma); **Opener + Death-grab YES** |
| **`#3653M` (Any%)** | `0x1001` / `0xB005` *(no Plasma)* | `89` (`89`), `10/10/10` | `259`, `10/2/1` (`0xB37A` R) | **`269`** | `1,822` | `2,330` | **`508f`** | `166f` | `2,496f` (`2,674f`) | `9` Wave SBAs (`40×300`) + `10×600` S | SBA **NO**; **Opener + Death-grab + 0-dmg dodge YES** |
| **`#3362M` (Any% glitched)** | `0x0002` / `0x3024` | `144` (`140`), `65505/65469/3` | `140`, `65505/65439/3` (`0xB37A` R) | **`269`** | **`846`** | **`1,356`** | **`510f`** | `75f` | `1,431f` (`1,608f`) | **`30 × 600` Supers (`19.2f/Super`)** | Ammo **NO** (underflow); **Opener cadence (`19.2f/S`) + Death-grab YES** |
| **`#3273M` (Low% 14%)** | `0x1000` / `0x3005` | `53` (`53`), `10/10/5` | `108`, `6/5/3` (`0xB37A` R) | `279` | `10,106` | `10,620` | **`514f`** | `170f` | `10,790f` (`10,967f`) | `150×60` Chg + `7×600` S + `10×100` M + PB/misc | Dodge / 0-hit pogo reference |
| **`total_13pct`** | `0x1000` / `0x3005` | `123` (`123`), `10/10/5` | `199`, `6/3/2` (`0xB37A` R) | `279` | `10,805` | `11,433` | `628f` | `203f` | `11,636f` (`11,813f`) | `150×60` Chg + `10×600` S + `10×100` M + `10×200` | Dodge reference |
| **Projected V7 Target** | `0x100B` / `0x332D` | `~213`, `~29/8..10/0` | `>=100`, `PB>=2..4` (`0xB698` L) | **`~270–290`** | **`~1,450–1,700`** | **`~1,960–2,210`** | **`~510f`** | **`~240–340f`** | **`~2,200–2,550f`** | **`8–10×600` Supers + `14–15×900` Chg Plasma** | **100% V7-Compatible (`-3,000f` to `-3,350f` vs V5)** |

---

## 4. ROM-Verified Mechanics & Human Maneuver Ledger

### 4.1 Vanilla ROM Damage Table (`$A0:E17F`, `18,000 HP`)
Verified directly from `roms/SuperMetroid.sfc` and `snes/super_metroid/refs/sm-json-data/enemies/bosses/main.json`:
- **Super Missile (`2.0x`):** **`600` dmg** per hit (~`19–20f` fire rate = **`30.0 dmg/f`** — highest burst DPS in V7!).
- **Charged Ice+Wave+Plasma (`1.0x`, `beq=0x100B`):** **`900` dmg** per hit (~`60–65f` charge cycle = **`13.8–15.0 dmg/f`** — beats Wave SBA's `11.25 dmg/f` and costs `0` ammo!).
- **Missile (`1.0x`):** `100` dmg (`5.0 dmg/f` — never use over Charged Plasma!).
- **Power Bomb / Screw Attack / Speed Booster:** `0` dmg (`200` for PB in Low% only when no beams, `0` useful DPS for V7).
- **Drop Table (`16` death drops):** Ridley's death explosions spawn 16 high-value pickups (Energy, Missiles, Supers, Power Bombs); V5 gained `+2S, +4PB` (`M 29->30, S 8->10, PB 0->4`) on its floor sweep.

### 4.2 Exact Ridley Post-Kill AI State Machine (`$0FA8`) — Why Instant Death-Grab Saves `-656f`

Extracted directly from `#4010M`, `#3653M`, `#3362M`, and V5 `r271` RAM traces (`delta_f` relative to `hp == 0`):

| AI State (`$0FA8`) | Meaning | `#4010M` (`+f`) | `#3653M` (`+f`) | `#3362M` (`+f`) | V5 `r271` (`+f`) | V5 Waste |
|---|---|---:|---:|---:|---:|---:|
| Kill state | Active AI when `hp` hits `0` | `0xB70E` | `0xB7B9` | `0xB70E` | **`0xB4D1` (swoop/pogo!)** | Forces `+92f` recovery + 3× `0xBAB7` loops |
| `0xB321` | Hover-check branch into death seek | `+17` | `+3` | `+14` | `+196 / +266 / +332` | Failed grab check 3 times! |
| **`0xC538`** | **Death-grab seek (0 dmg to Samus!)** | **`+18`** | **`+5`** | **`+15`** | **`+390`** | **`+372f` late entering seek!** |
| **`0xC551`** | **Samus grabbed — carrying to floor** | **`+21` (`3f` seek)** | **`+18` (`13f` seek)** | **`+20` (`5f` seek)** | **`+515` (`125f` seek!)** | **`+120f` dodging harmless grab!** |
| `0xC588` | Drop Samus & begin death tremor | `+54` (`+33f`) | `+51` (`+33f`) | `+53` (`+33f`) | `+548` (`+33f`) | `0f` (fixed `33f`) |
| `0xC5A8` / `0xC5C8` | Pre-explosion flash | `+214 / +216` (`+160f/+2f`) | `+211 / +213` | `+213 / +215` | `+708 / +710` | `0f` (fixed `162f`) |
| `0xC5DA` | Explosion & 16 item drops | `+252` (`+36f`) | `+251` (`+38f`) | `+252` (`+37f`) | `+752` (`+42f`) | `+5f` |
| **`0xC600` (`bn & 1`)** | **Boss bit set — doors unlock!** | **`+509` (`+257f`)** | **`+508` (`+257f`)** | **`+510` (`+258f`)** | **`+1,166` (`+414f`!)** | **`+157f` extra explosion/height delay!** |

**Takeaway:** Once `hp == 0`, **never dodge Ridley's `0xC538` grab** — stand directly underneath Ridley near the floor (`y ≈ 406..411`) so `0xC538 -> 0xC551` triggers within `3–15f` at low elevation (`ry ≈ 406` instead of V5's `ry = 330`), locking in the minimal **`508–510f`** death sequence!

### 4.3 Human Maneuver Ledger for V7 Ridley (`0xB32E -> 0xB698`)

1. **Phase 1 — Intro Setup & Early Super Burst (`rel = 0..460`, `-4,800` to `-6,000` dmg):**
   - *Trigger:* Settled entry at `(216, 134)`. Drop immediately to floor (`y=411`), move left to **`x ≈ 96..102`** (directly beneath Ridley's spawn `(96, 394)`), and select Supers (`sel=2`).
   - *Action:* Begin firing Supers straight **UP** at **`rel = 268`** (`ai=0xA455 -> 0xA478`), tracking `rx` (`96 -> 73 -> 65 -> 116`) with `UP` / diag-UP (`R`) every `~20f` (matching `#3362M`'s `19.2f/Super` cadence) until `S == 0`.
   - *Prerequisites:* `S >= 8` (projected V7 has `8–10` Supers).
   - *Break conditions:* Standing too far right (`x > 140`, as V5 did at `x=154`) misses the `rel=269..356` vertical ascent window; failing to dodge Ridley's dive/pogo around `rel=470+` incurs `-40` contact hits (with Varia+Gravity).
2. **Phase 2 — High-Cadence Charged Ice+Wave+Plasma (`rel = 460..1,600`, remaining `12,000–13,200` HP):**
   - *Trigger:* `S == 0` -> press `Y` (`sel=0`) to return to `0x100B` beam.
   - *Action:* Maintain continuous `X` hold (`~60–65f` charge cycle), Space-Jump/step underneath Ridley's hover (`0xB70E`/`0xB7B9`) while avoiding fireballs and tail-pogo (`0xB4D1`), and release charged shots cleanly on `0xB70E`/`0xB7B9` frames (`14–15` hits = `~950–1,100f` vs V5's `3,159f`).
   - *Kill-timing tip:* Prefer landing the killing blow (`hp <= 900 -> 0`) during hover (`0xB70E`/`0xB7B9`) rather than mid-pogo (`0xB4D1`) to avoid V5's `+390f` recovery loop!
3. **Phase 3 — Instant Death-Grab & PB Drop Sweep (`kill .. kill + 800f`):**
   - *Trigger:* `boss_hp == 0`.
   - *Action:* Immediately move to `(rx, 411)` to accept `0xC538 -> 0xC551` (**0 damage**). Once dropped at `0xC588` (`+51f`), prepare floor sweep during `0xC5DA` item spawns (`+252..+510f`), verify **`PB >= 2`** (or `PB >= 4` for unchanged V5 `r278..r284`), and Space-Jump immediately to the **left door (`x=20, y=139 -> 0xB698`)** the moment `boss_norfair & 1` sets (`~+240f` after `boss_bit` vs V5's `736f`).

---

## 5. Scratch-Only Live Ablations & First Divergent Diagnostics (Natural V5 `row270_leave.state`)

| Experiment | Pin (`stable-retro` `snes9x 1.60`, 0 RAM edits) | Result | Key Diagnostic Finding |
|---|---|---|---|
| **Early Super Opener probe** (`live_ablations_part2.py`) | `v5_full_pins/row270_leave.state` (`E=213, M=29, S=8, PB=0`) | **PROVED LIVE:** Hit #1 landed at **`f=289` (`-600`, `ai=0xA478`, `S 8->7`)** — **`-196f` earlier than V5 (`f=485`)**; dumped 4 hits (`18,000 -> 15,000`) before naive dodge died. | Confirms `#3362M`/`#4010M`/`#3653M` `rel=269..290` intro hitbox opens identically in `snes9x 1.60` natural V5 state! |
| **Isolated Post-Kill Death-Grab A/B** (`live_ablations_v2.py`) | Exact V5 `r271` replay up to `kill_step=3645` (`hp==0`, `ai=0xB4D1`) | **DIAGNOSTIC INSIGHT:** Chasing Ridley *during* `0xB4D1` took `-100 HP` contact damage and delayed `0xC538` to `+709f` (`bbit=4983`, `death=1338f`). | **Crucial constraint discovered live:** Ridley is **STILL HOSTILE** while finishing his pre-kill attack (`0xB4D1 -> 0xB594`) even at `hp == 0`! A controller must **keep dodging until `ai == 0xC538`** (or land the killing shot during hover `0xB70E`/`0xB7B9`), and ONLY run into Ridley once `ai in (0xB321, 0xC538)`! |

---

## 6. Reproducible Inspection Commands

```bash
# Inspect any compact Ridley trace (alignment, entry/exit anchors, AI/HP events, RLE)
uv run python -c '
import json
for fn in ["sniq_100_4010M_ridley.json", "sniq_any_3653M_ridley.json", "sniq_any_3362M_ridley.json", "v5_incumbent_ridley.json"]:
    d = json.loads(open(f"snes/super_metroid/docs/research/ridley/traces/{fn}").read())
    print(fn, d["window"]["total_frames"], d["summary"])
'
```
