# Super Metroid V7 Clean — Route-Specific TAS Extraction Playbook

> **Assignment Boundary:** Extraction and research playbook only. No active route, controller, policy, or `STATUS.md` files were modified, and the verified active V7 Clean frontier remains **r218** (`185,930f`, `0xD5EC`, SHA-256 `2ec28494890019fe…`). Downstream baselines use verified natural `stable-retro` `snes9x 1.60` replays of `v5_grapple_skip_clean.npz` (`379,723f`, SHA-256 `1507fd3b…`); V7 downstream inventories and joins are explicitly labeled **projected**.

---

## 1. Companion Deep-Dive Reports & Machine-Readable Trace Index

All compact machine-readable traces preserve **neutral (`0x0000`) RLE holds, lag counts, signed speeds/subpixels (`svx, smx, svy`), pose, facing, aim, entry/exit anchors, RNG, and boss/room event ledgers**, verified against raw `.lsmv` `F`-lines (`lsmv[f-2] == WRAM[$008B]`):

| Priority | Report | Machine-Readable Traces |
|---|---|---|
| **1 — Post-G4** | [`post_g4/RESEARCH_REPORT.md`](../post_g4/RESEARCH_REPORT.md) | `post_g4/traces/{sniq_100_4010M,sniq_any_3653M}_{tourian_traversal,mother_brain,escape}.json`, `sniq_any_3362M_mb3_non_xray.json`, `v5_incumbent_{mother_brain,escape}.json` |
| **2 — Ridley** | [`ridley/RESEARCH_REPORT.md`](../ridley/RESEARCH_REPORT.md) | `ridley/traces/{sniq_100_4010M,sniq_any_3653M,sniq_any_3362M,sniq_low_3273M,v5_incumbent}_ridley.json` |
| **3 — Candidates & Playbook** | [`v7_tas_playbook/PLAYBOOK.md`](PLAYBOOK.md) *(this file)* | `v7_tas_playbook/traces/{sniq_100_4010M_plasma_detour,sniq_any_3653M_red_kihunter_return,sniq_any_3653M_colosseum_return,sniq_100_4010M_gt_reverse_skip_incompatible,v7_r218_to_r227_first_divergence}.json` |

*(Telemetry decoding note: in raw WRAM captures, `$0B2E` `vy` is stored unsigned 16-bit where `65535` is signed `-1` wraparound; all trace anchors expose signed `svx`, `smx`, `svy` via `$0A1E` facing and `$0B36` vertical direction.)*

---

## 2. On-Disk Movie Sync & Failure Audit (All 20 Cataloged Movies)

### 2.1 Synced Native-Core Oracle Captures (`lsnes rr2-beta25`, `bsnes v085 Compatibility core`, vanilla ROM SHA-256 `12b77c4bc9c1…`)

| Movie File (`snes/super_metroid/tas/ref/`) | TAS ID / Cat | Sync Status | Full-Movie Proof | Controller Alignment (`lsmv[f-2] == $008B`) | V7 Transferability Role |
|---|---|---|---|---:|---|
| `sniq_100_4010M.lsmv` | `#4010M` 100% | **SYNCED** | `222,788/222,788f` → `0x91F8`, `ev0e=1`, `bn=3`, `bt=2` | **99.96–100.0%** across all windows | Screw-Attack Ice Zeb Skip, Metroids, Baby Skip, Plasma Detour (`3,044f`); **EXCLUDES** X-Ray MB3, Esc4 `vy=36`, Draygon Blue-Suit Colosseum, reverse GT skip |
| `sniq_any_3653M.lsmv` | `#3653M` Any% | **SYNCED** | `129,712/129,712f` → `0x91F8`, `ev0e=1`, `bn=1`, `bt=2` | **100.0%** across all windows | Clean Ice Zeb Skip + `36` M-eq Glass/MB1 + `1,147f` MB2 (`0x100B`), Clean Climb spark (`481f`), Red Kihunter Return (`678f`, `0 PB`, exact `0xB5D5->0xB585->0xB6EE`), Colosseum no-Blue-Suit (`856f`), Ridley `508f` death-grab; **EXCLUDES** X-Ray MB3, Wave SBA |
| `sniq_any_3362M.lsmv` | `#3362M` Any% | **SYNCED** | `135,769/135,769f` → `0x91F8`, `ev0e=1`, `bn=1`, `bt=2` | **100.0%** across all windows | **GLITCHED AMMO UNDERFLOW (`M~65505`) — DO NOT COPY AMMO.** Valid strictly for non-X-Ray MB3 close-range Hyper (`751f`) and Ridley `rel=269` Super opener (`19.2f/S`) + `510f` death-grab |
| `sniq_low_3273M.lsmv` | `#3273M` Low% 14% | **SYNCED** | `167,797/167,797f` → `0x91F8`, `ev0e=1`, `bt=2` | **100.0%** across all windows | Ridley Charge-only pogo/dodge reference; non-X-Ray MB3 Hyper (`765f`) corroboration |
| `total_13pct_charge_speed.lsmv` | `13%` Chg+Spd | **SYNCED** | `182,797/182,797f` → `0x91F8`, `ev0e=1`, `bt=2` | **100.0%** across all windows | Cross-category Ridley (`11,813f`) & non-X-Ray MB3 (`805f`) corroboration |

### 2.2 Non-Synced / Blocked / Out-of-Scope On-Disk Movies
- **Snes9x 1.43 `.smv` (5 movies + converted `.bk2`):** `saturn_rbo_2078M.smv`, `namespoofer_low_speed_2220M.smv`, `saturn_low_ice_2202M.smv`, `taco_kriole_any_1368M.smv`, `cpadolf_xray_1978M.smv` — **BLOCKED:** no Snes9x 1.43 oracle binary installed on host; `stable-retro` `snes9x 1.60` desyncs from 1.43 timing/lag drift (per `tas/ref/ORACLE_ENV.md`).
- **BizHawk `.bk2`/`.bkm` (3 movies):** `sniq_100p.bk2` (covered identically by native `sniq_100_4010M.lsmv`), `nymx_ed_100map_5110S.bk2` (legacy BizHawk 1.7.0 `.bkm`), `moozooh_smtc4.bk2` (non-vanilla Map Rando) — **BLOCKED:** Linux BizHawk `libsnes` segfaults headless.
- **Out-of-scope / non-vanilla `.lsmv`/`.smv` (7 movies):** `cpadolf_gt_2558M.lsmv` (GT ACE), `sniq_geg_3768M.lsmv` (GEG), `sniq_geg_5238M.lsmv` (PAL ROM SHA `640acb63…` + GEG), `sniq_any_wip.lsmv` (stops pre-Maridia), `nymx_sniq_sporespawn_4481S.lsmv` (Spore Spawn only), `hero_bubbleroom.smv`, `hero_kraid_entry.smv`.

---

## 3. Ranked V7 Route Payback Matrix (Equivalent Boundaries)

Ranked by **net V7-compatible frames saved**, weighted by evidence quality, confidence, implementation effort, and successor-join risk:

| Rank | Candidate Window (V5 Row / Rooms) | V5 Clean Baseline | V7-Compatible Target | **Net Gain** | Evidence Tier | Confidence | Impl Effort | Successor-Join Risk | Key Constraints / Verdict |
|---:|---|---:|---:|---:|---|---|---|---|---|
| **1** | **Post-G4 Mother Brain Ice Zeb Skip + Fast MB2 + Close MB3 + `r310` Detour Elimination** (`r310` + `r331..r332`) | `25,317f` (`10,469` + `14,848`) | **`~11,500f`** (`r310 = 0f`) | **`~-13,820f`** (`-3:50.3`) | ROM + 5 synced TAS + live MB3/Glass ablations | **High** | Medium-High | Low *(once `max_E=499` via Ridley Tank)* | **Structural jackpot:** V5's `r310` detour wouldn't even cover 4 Zebs on V7 (`max_S=10`). Ice Zeb Skip drops P1 ammo to `36` M-eq (V7 has `51` M-eq = `+15` surplus!) and needs `0` Reserve (`498-300=+198 HP`). |
| **2** | **Immediate Frontier: Plasma Detour** (`r219..r227`, `0xD5EC..0xD2AA..0xD408`) | `11,164f` (`10,801f` `r220..r227`) | **`~3,600–4,200f`** | **`~-7,000f`** (`-1:56.7`) | 2 synced TAS (`#4010M` `3,044f`, `#3653M` `3,513f`) + live V7 `r218->r227` probe | **High** | Medium | **Very Low** *(directly extends r218 frontier!)* | Unchanged V5 `r219..r226` already chain verbatim from V7 `r218` to `0x100B` Plasma (`v7_r218_to_r227_first_divergence.json` diverges at `r227 rel=1,591`). Inner 5-room loop (`5,464f -> ~2,150f`) + Space-Jump Plasma Spark (`5,337f -> ~1,400f`) require **0 ammo** and **0 Screw Attack**. |
| **3** | **Post-G4 Escape to Ship** (`r333..r339`, `0xDE4D..0x91F8`) | `8,158f` | **`~3,650f`** *(clean, no `vy=36`)* | **`~-4,500f`** (`-1:15.0`) | 2 synced TAS + **LIVE V5 Climb proof (`583f`, `-766f`)** | **High** | Low-Medium | **None** *(end of game!)* | Pure speed + Space Jump + clean Climb vertical shinespark (`#3653M` `481f`, live V5 `583f`); zero downstream join risk! |
| **4** | **Ridley Boss Fight** (`r271`, `0xB32E -> 0xB698`) | `5,546f` | **`~2,200–2,550f`** | **`~-3,150f`** (`-52.5s`) | ROM + 5 synced TAS + live `f=289` opener & post-kill A/B | **High** | Medium | Low *(must exit `PB >= 2..4` to `0xB698`)* | `8–10` Supers (`rel=269+`) + tight Charged `0x100B` Plasma + instant `0xC538` death-grab (`510f` vs `1,166f`). Zero Tourian ammo conflict (Gunship + Metroids refill). |
| **5** | **Post-G4 Big Boy Classic Baby Skip + Recharge Skip** (`r321..r325`, `0xDCB1..0xDD2E`) | `4,462f` (`3,331` + `1,131`) | **`~1,450f`** | **`~-3,010f`** (`-50.2s`) | 2 synced TAS (`#4010M` `1,371f`, `#3653M` `1,392f`) | **Medium-High** | Medium | Low *(requires `E >= 400` entering `0xDCB1`)* | Key on `0xED7F` Hopper `x` & `0xEEBF` Baby `(x,y)` RAM coordinates (`x=595 -> x=762 -> fly left`); skips Recharge `0xDD2E` automatically. |
| **6** | **Red Kihunter Return (`r279`) + Wasteland Return (`r278`)** (`0xB5D5 -> 0xB585 -> 0xB6EE`) | `7,103f` (`2,927` + `4,176`) | **`~2,100–2,500f`** | **`~-4,700f`** (`-1:18.3`, `-3,498f` on `r279` alone) | Synced `#3653M` exact-door match (`0xB585` `678f`, `0 PB`!) + `#4010M` (`717f` `0xB5D5`) | **Medium-High** | Medium | Medium *(saves `2 PB`! Relaxes Ridley exit PB to `>=2`)* | `#3653M` matches V5 `r279` exact doors (`0xB5D5->0xB585->0xB6EE`) in `678f` with `0 PB` (via shinespark); even without carried `sc=4`, Space Jump + Screw Attack + single spark saves `~3,000f+`. |
| **7** | **Post-G4 Metroid Rooms 1–4** (`r313..r316`, `0xDAE1..0xDBCD`) | `4,407f` | **`~1,870f`** | **`~-2,540f`** (`-42.3s`) | ROM `$B4:EF60` + 2 synced TAS (`#4010M` `1,553f`, `#3653M` `1,709f`) | **High** | Low-Medium | Low *(must exit Met4 full `30M/10S/499E`)* | 1 Ice shot + 1 Super Missile (`600` dmg > `500` HP) + sweep drops on forward path. Net ammo positive (`#3653M` gains `+9S, +8M, +269E`). |
| **8** | **Colosseum Recharge Skip** (`r215`, `0xD72A -> 0xD913`) | `3,346f` | `~900–1,000f` *(if HP solved)* | `~-2,400f` | Synced `#3653M` (`856f`, `-70 HP`) + live V7 `r214` probe | **Low-Medium** | Medium | **HIGH** *(V7 enters at `E=85`; V5 `r217` costs `75 HP`!)* | **DEFER:** `#4010M` (`464f`) relies on incompatible Draygon Blue Suit (`spark=1`). Without Blue Suit, `#3653M` still loses `70 HP`. Live V7 `r214` (`E=85`) hit a barrier at `x=1573` and cannot survive V5 `r217` (`-75 HP`) without jointly cleaning Draygon exit HP or `r217` East Cactus Alley. |
| **9** | **Golden Torizo** (`r251`, `0xB283 -> 0xB6C1`) | `3,664f` | `~2,500–2,800f` *(fight)* | `~-900f` *(fight opt only)* | **NEGATIVE PROOF:** `#4010M` (`1,615f`) skips GT from right! | **Low** | Medium | Medium | **`#4010M` DOES NOT TRANSFER:** `#4010M` enters from the right (`0xB6C1`, Screw Attack already owned) and leaves GT alive (`hp=13,350`). V7 enters from the left (`r250`) where the right Screw Attack door is grey-locked until GT dies. Keep V5 Charge fight or modest Super/Plasma cadence cleanup later. |

---

## 4. Candidate Deep-Dive Notes (Frontier & Conditional Decisions)

1. **Immediate Frontier `r218 -> r227` (`traces/v7_r218_to_r227_first_divergence.json`):**
   - Scratch replay from natural V7 `r218` (`0xD5EC`, `E=258, M=0/20, S=1/5, PB=3/5, beq=0x1007`) shows unchanged V5 actions `r219..r226` **chain verbatim** all the way through Plasma Beam pickup (`beq=0x100B`) and back to Plasma Spark (`0xD340`, `E=195`), with the **first positional divergence at `r227 rel_f=1,591`** (`(476, 90)` vs V5 `(476, 95)`).
   - Replacing V5's slow `r220..r227` (`10,801f`) with `#4010M`/`#3653M`-derived Space Jump + fast Plasma Room (`0xD2AA`: pickup at `rel=145`, Plasma+Wave+Ice pierces the 4 green Space Pirates on exit with `0` ammo in `~1,020f` vs V5 `2,398f`) delivers **`~-7,000f` directly on the live frontier** while advancing V7 cleanly toward Lower Norfair!
2. **Late Brinstar Reserve/Ammo Detour (`r310`, `10,469f`) Verdict:**
   - **DO NOT KEEP `r310` ON V7.** As proved in [`post_g4/RESEARCH_REPORT.md`](../post_g4/RESEARCH_REPORT.md) §1, because V7 already collected Early Supers in `r39`, running V5's `r310` still leaves V7 `21` Missile-eq short of V5's 4-Zebetite strategy (`61` vs `82` eq). Conversely, with **Ice Zebetite Skip** (`36` M-eq demand) + **Ridley E-Tank (`max_E=499`)**, V7 has `+15` M-eq and `+198 HP` surplus with **`0` Reserve Tanks**, making `r310` 100% obsolete (**`-10,469f` free!**).

---

## 5. Top Three Implementation Tickets (Strict Execution Order)

### Ticket 1 — Advance Live V7 Frontier Through Fast Plasma Detour (`r219..r227`, est. `-7,000f` vs V5)
- **Why #1:** Sits **directly on top of the verified active V7 frontier (`r218`)** with zero unverified upstream gap, very low successor-join risk, and immediate `-7,000f` payback + unlocks `beq=0x100B` (Plasma+Wave+Ice) for all downstream bosses.
- **Boundaries:** Natural V7 `r218` leave (`0xD5EC`, `(216,139)`, `E=258, ieq=0x3325, beq=0x1007`) → settled Oasis entry (`0xD408`, `(109,93)`, `beq=0x100B`, `E >= 200`, `PB >= 3`).
- **TAS Patterns to Adapt:** [`traces/sniq_100_4010M_plasma_detour.json`](traces/sniq_100_4010M_plasma_detour.json) (`0xD2AA` `pickup_rel=145`, Plasma+Wave+Ice pirate sweep in `~1,020f`, Space-Jump Kassiuz `~600f` round-trip, fast Plasma Spark `~1,400f` round-trip).
- **Clean Verification Gate:** Natural-entry chain from verified V7 `r218` pin (`0` RAM writes, `mw=1` safe), matching or exceeding V5 `r227` exit `E/PB` into `0xD408`.

### Ticket 2 — Post-G4 Mother Brain Ice Zebetite Skip + Fast MB2 + Close-Range MB3 + `r310` Detour Deletion (est. `-13,820f` vs V5)
- **Why #2:** Single largest net gain in the entire game (`-10,469f` `r310` elimination + `-3,350f` in `0xDD58`) AND structurally required for V7's Tourian ammo budget (`max_M=30, max_S=10`).
- **Boundaries:** `r309` (`0x99BD`) straight to `r311` (`0xA66A`, skipping `r310` entirely) and `0xDD58` settled entry (`E >= 420/499`, `R=0`, `M >= 15`, `S >= 7`, `ieq=0x332D` Screw Attack ON, `beq=0x100B`) → settled `0xDE4D` Escape 1 entry (`ev0e=1`, `E >= 300`).
- **TAS Patterns to Adapt:**
  1. [`post_g4/traces/sniq_any_3653M_mother_brain.json`](../post_g4/traces/sniq_any_3653M_mother_brain.json) & [`sniq_100_4010M_mother_brain.json`](../post_g4/traces/sniq_100_4010M_mother_brain.json): RAM state-driven **Ice Zebetite Skip** (non-spin Zeb1 boost at `y≈85..115`, `DOWN+X` freeze Rinka3 `(823,166)` while `y≈130..147`, ground-run `pose=10` left off frozen Rinka3 so Screw Attack stays inactive — no pause menu!).
  2. **6-hit Glass PLM (`$84:D6DE`) + MB1** from `x≈158..170` (`<= 36–38` M-eq).
  3. **Fast MB2 Charged `0x100B`** (`~58f/hit`, pre-charged on rise, `~1,150–1,250f`).
  4. [`post_g4/traces/sniq_any_3362M_mb3_non_xray.json`](../post_g4/traces/sniq_any_3362M_mb3_non_xray.json): **Non-X-Ray Close-Range Hyper Beam** (`x≈140..170`, `~20f/shot`, `~800–900f` vs V5 `1,479f`).
- **Clean Verification Gate:** Natural-entry proof from `row328_leave.state` (and later V7 natural `r328` pin with `max_E=499, max_R=0, max_M=30, max_S=10`), confirming `zebMax == 1`, `ev0e == 1`, `E >= 250` on exit to `0xDE4D`.

### Ticket 3 — Ridley Early-Super + Charged Plasma + Instant Death-Grab (`r271`, est. `-3,150f` vs V5) + Post-G4 Clean Escape (`r333..r339`, est. `-4,500f` vs V5)
- **Why #3:** Pairs the highest-confidence boss optimization (`r271`, `-3,150f`) with the zero-join-risk endgame finisher (`r333..r339` Escape, `-4,500f`, where Climb `583f` is already proved live on natural V5 `row336_leave.state`), totaling **`~-7,650f` (`-2:07.5`)** with low-to-medium effort! *(Follow immediately with Ticket 4: `r279` Red Kihunter Return `-3,498f` + Tourian Metroids/Baby Skip `-5,550f` once the V7 frontier reaches LN & Tourian.)*
- **Ridley Boundaries & Contract:** Natural `0xB32E` settled entry (`E >= 180`, `S >= 8`, `PB=0`, `beq=0x100B`) → settled `0xB698` left-door exit (`bn & 1 == 1`, **`PB >= 4`** if V5 `r278..r284` unchanged, or **`PB >= 2`** once `r279` is upgraded).
- **Critical Live Guard from Scratch A/B:** Keep dodging while `hp == 0` until `boss_ai in (0xB321, 0xC538)` (Ridley remains hostile during pre-kill `0xB4D1`!), then step directly under Ridley near `y=406` to trigger `0xC538 -> 0xC551` in `< 20f` (`death ≈ 510f` vs V5 `1,166f`).
- **Escape Boundaries & Contract:** Natural `0xDE4D` entry (`E >= 250`) → `0x91F8` Gunship launch (`~3,650f` clean using Speed Booster in `0xDEA7`/`0x91F8`, clean Space Jump in `0xDEDE`/`0x92FD`, and the live-proved `x > 125` short-charge vertical shinespark in `0x96BA`).

---

## 6. Reproducible Verification Commands

```bash
# Audit all 19 generated research traces (alignment %, frame bounds, lag, events, RLE counts)
uv run python -c '
import json
from pathlib import Path
root = Path("snes/super_metroid/docs/research")
for p in sorted(root.glob("*/traces/*.json")):
    if p.parts[-3] == "draygon":
        continue
    d = json.loads(p.read_text())
    w = d.get("window", {})
    al = d.get("source", {}).get("controller_alignment", {})
    rel = str(p.relative_to(root))
    tot = w.get("total_frames", "-")
    lag = w.get("lag_frames", "-")
    pct = al.get("best_offset_match_pct", "-")
    print(f"{rel:64s} tot={str(tot):>5} lag={str(lag):>4} align={pct}")
'

# Validate docs & manifest test suite (headless Qt)
QT_QPA_PLATFORM=offscreen uv run pytest tests/test_docs.py -q
```
