# Super Norfair v1.1 — HELL Mode RBO Clean Route & Economy Plan

ROM-verified mechanics audit, fastcore compatibility check, fastest viable Clean HELL Mode RBO route from the verified R46 frontier (`0xA7DE`) to Gunship Credits, reusable skill inventory, and post-clear R0–R46 speed-shave roadmap.

- **Target ROM:** `roms/SuperMetroid_SuperNorfair.sfc` (4 MiB, `4,194,304` B, sha1 `3bf91061c853398951cf12f5aaaf5f5e9266d57c`, patched from vanilla `SuperMetroid.sfc` via `roms/patches/Super_Norfair-v1.1.ips`, 4,707 IPS hunks).
- **Verified Clean Baseline:** Rows 0–46 (`34,235f` / `569.65s`), settled in Business Center (`0xA7DE`) with `E=77/299`, `R=0/0`, `M=5/15`, `S=1/5`, `PB=0/0`, `items=0x1104` (Morph, Bombs, Hi-Jump), `beams=0x1000` (Charge), `0/4` bosses, `HEAT: HELL ($09EC=7)`.
- **Strict Rules:** Zero RAM writes, zero state loads in committed actions, zero opposing D-pad frames, `$09EC == 7` on every row, strict RBO boss order (**Ridley → Draygon → Phantoon → Kraid → Mother Brain → Escape → Credits**).

> **Current work order and corrections (2026-12-30):** `docs/plan.md`, "Super Norfair v1.1 — HELL Mode RBO: finish plan". Act 5 should carry a Blue Suit, not a Flash Suit.

---

## 1. ROM-Verified Super Norfair v1.1 Mechanics (Direct Binary + Live Emulator Proof)

Every mechanic below was verified by disassembling `Super_Norfair-v1.1.ips` against vanilla `SuperMetroid.sfc` AND running live snes9x probes against `SuperMetroid_SuperNorfair.sfc`. Several critical corrections vs prior docs are flagged with **CORRECTION**.

### 1.1 Exact HELL Heat, Lava, and Acid Rates (`$09EC == 7`)

Heat/lava/acid fixed-point per-frame rates live at `$DF:F800` (heat), `$DF:F9A0` (lava), `$DF:FB40` (acid), indexed by preset table `$DF:FEBA` (Preset 7 offset `0x016C`, normalized via `$82:FBD8`) and region classifier `$DF:FE41` (Brinstar room-index lookup at `$DF:FE81`, Norfair split at `$DF:FE57`).

> **CORRECTION vs `ROUTE_SUPER_NORFAIR_RBO.md`:**
> 1. Brinstar HELL rates are gentler than previously documented: **Green `2.00`**, **Pink `2.25`**, **Red `2.50`**, **Kraid `5.00` E/s** (not `2.48 / 3.65 / 4.83 / 6.00`).
> 2. **Lava Dive Room (`0xAF14`, Norfair idx `0x25`) is classified as UPPER Norfair (`10.00 E/s` heat, `30.0 E/s` lava)** — Lower Norfair (`20.00 E/s` heat, `120.0 E/s` lava) starts at **`0xAF3F` (Lower Norfair Elevator, idx `0x26`)** and `idx >= 0x34` (`0xB1BB..0xB741`).
> 3. **Mother Brain's Room (`0xDD58`, Tourian idx `0x0A`) has `0.00 E/s` heat drain from frame 0!** `$DF:FF20` explicitly skips spawning heat FX `$F761` when `area == 5 && room_idx == 0x0A`, and `0xDD58`'s FX header is untouched. Acid in `0xDD58` still deals `510 E/s` — never fall in acid.

| Region ID | Area / Sub-Region | Rooms / Classifier (`$DF:FE41`) | HELL Heat (E/s) | HELL Lava (E/s) | HELL Acid (E/s) |
|---:|---|---|---:|---:|---:|
| `0` | Crateria | Area 0 (incl. Forgotten Highway, Escape Climb/Parlor/Landing) | **1.30** | 5.0 | 5.0 |
| `1` | Blue Brinstar | Area 1 (`0x9E9F..0xA1D8`) | **1.30** | 5.0 | 5.0 |
| `10` | Green Brinstar | Area 1 (`0x9AD9, 0x9BC8, 0x9C07, 0x9E52, 0x9FBA, 0xA011, 0xA051...`) | **2.00** | 10.5 | 10.5 |
| `11` | Pink Brinstar | Area 1 (`0x9B5B, 0x9CB3, 0x9D19, 0x9DC7, 0x9E11, 0xA07B, 0xA0D2, 0xA130, 0xA15B...`) | **2.25** | 11.0 | 11.0 |
| `12` | Red Brinstar | Area 1 (`0xA253, 0xA2F7, 0xA322, 0xA37C, 0xA3AE, 0xA3DD, 0xA408, 0xA447, 0xA618...`) | **2.50** | 11.5 | 11.5 |
| `9` | Kraid / Warehouse | Area 1 (`0xA471, 0xA4B1, 0xA4DA, 0xA521, 0xA56B, 0xA59F, 0xA641, 0xA6A1, 0xA6E2`) | **5.00** | 12.0 | 12.0 |
| `2` | Upper Norfair | Area 2, `idx < 0x34` except `0x26` (includes **Lava Dive `0xAF14`**!) | **10.00** | **30.0** | 30.0 |
| `3` | Wrecked Ship | Area 3 | **12.00** | 60.0 | 60.0 |
| `4` | Maridia | Area 4 (includes Glass Tube `0xCEFB`, West/East Tunnels `0xCF54/0xCF80`) | **15.00** | 30.0 | 30.0 |
| `8` | Lower Norfair | Area 2, `idx == 0x26` (`0xAF3F` LN Elev) or `idx >= 0x34` (`0xB1BB..0xB741`) | **20.00** | **120.0** | 120.0 |
| `5` | Tourian (except MB) | Area 5, `idx != 0x0A` (includes Metroids 1–4, Big Boy, Escape 1–4) | **20.00** | 510.0 | 510.0 |
| `5` (`0x0A`) | **Mother Brain (`0xDD58`)** | Area 5, `idx == 0x0A` (skipped by `$DF:FF20`) | **0.00** | 510.0 | 510.0 |

*Note:* Heat only ticks during ordinary gameplay (`gs == 8`) and Reserve Auto-Refill (`gs == 0x1B`); door transitions (`gs == 9/11`), pause menu (`gs == 0x0F`), and item message boxes (`~71f`) drain **0 HP**. Elevators accumulate heat on arrival.

### 1.2 Gravity Suit & Damage Reductions

> **CRITICAL FINDING (`$A0:A463`, `$8D:E37D`, `$90:81DC`, `$90:E9DC`, `$A9:C563`):**
> **Gravity Suit (`0x0020`) gives ZERO defensive benefit anywhere in Super Norfair v1.1:**
> - Heat check `$8D:E37D`: `BIT #$0021 -> BIT #$0001` (Varia only).
> - Lava/Acid check `$90:81DC`: `BIT #$0020 -> BIT #$0000` (no Gravity resist).
> - Periodic damage check `$90:E9DC`: `BIT #$0020 -> BIT #$0000` (Varia only).
> - **Enemy contact/projectile damage check `$A0:A463`: `BIT #$0020 -> BIT #$0000`!** Gravity Suit no longer quarters enemy damage — every enemy and boss deals **full 1× suitless damage** even with Gravity Suit!
> - Mother Brain Rainbow Beam (`$A9:C563`): checks Varia bit 0 only -> **600 HP suitless (and 600 HP with Gravity!)**.
> - **Route consequence:** Since Draygon is defeated BEFORE Phantoon in RBO, there are **zero water rooms remaining after Wrecked Ship** -> **SKIP Gravity Suit (`0xCE40`) completely** (saves ~70–80s!).

### 1.3 Crystal Flash Under HELL Heat (Live Verified)

- **ROM code (`$90:D5A2`):** 100% vanilla. Requirements checked at **PB blast end (`~160–175f` after PB lay)**, NOT at PB lay:
  - Morphed, grounded (`vy == 0`, `$0B2C == $0B2E == 0`), **`E <= 50` (`CMP #$0033`)**, **`R == 0`**, **`M >= 10`**, **`S >= 10`**, **`PB >= 10` remaining** (i.e., **11 PB before laying** -> **`max_PB >= 15` is a hard mathematical minimum** to ever trigger Crystal Flash!).
  - Exact held-button match (`$90:D5B7 CMP`, NOT `BIT`): **`$008B == 0x0470` = `L + R + DOWN + X` ONLY** (holding any D-pad left/right or `B`/`A` cancels CF!).
- **Live-verified Lower Norfair (`20 E/s`) timing window:**
  - During the ~160f PB fuse/expansion before CF starts, Samus loses **`~53 HP` at `20 E/s`** (`~40 HP` at `15 E/s`, `~27 HP` at `10 E/s`).
  - **Lay PB at `E = 75..98` in Lower Norfair (`20 E/s`)** (valid window `56..103`; laying at `E <= 53` kills Samus before CF starts; laying at `E >= 105` misses `E <= 50`!).
  - Once triggered, CF heals at **`+420 E/s` minus `20 E/s` heat = `+400 E/s` net**, refilling **FULL `max_health` AND overflowing to fill ALL Reserve Tanks (`200/200 R`)** in `253f` (**`413f` / `6.88s` total** from PB lay to control returned!).
  - Net ammo spent per CF: **`-10 M, -10 S, -11 PB`**.

### 1.4 Reserve Tank Auto-Refill vs Manual Pause Refill (Live Verified)

- **Auto-Refill (`$09C0 == 1`)** triggers cleanly at `E == 0` (entering `gs = 0x1B`), transferring 1 HP/frame (`200f` for `200 R`).
- **CRITICAL:** Heat **continues draining during `gs = 0x1B`**!
  - At `10 E/s` (Upper Norfair): `200 R -> 167 HP` net (`83.3%`, verified live).
  - At `20 E/s` (Lower Norfair / Tourian): `200 R -> 133 HP` net (`66.7%`, loses `67 HP` during the `200f` refill).
- **Manual Pause Refill** (`gs = 0x0F`, heat paused): recovers **100% (`200/200 HP`)** at a cost of ~240f menu time (only needed if a Ridley line runs razor-close; our `599+200R` Wave-SBA plan clears Ridley with Auto-Reserve).

### 1.5 Added/Removed PLMs, Rooms, and Item Changes (All 261 Rooms Audited)

Only **4 rooms** had level data changed and **9 room states** had PLM changes across all 261 rooms:

| Room | Change in Super Norfair v1.1 | Impact on RBO Route |
|---|---|---|
| `0x9F64` Blue Brinstar E-Tank | Added Energy Recharge Station (`$B6DF`) at `(43,37)` | Used in Act 1 R10 |
| `0xE06B` Ceres Flat | Added Energy Recharge Station (`$B6DF`) at `(16,8)` | Unused (Ceres skipped) |
| `0xA6E2` Kraid's Varia Room | **Removed** Varia Suit Chozo (`$EF5B`) — room is **empty** | **SKIP `0xA6E2`** in Act 7 |
| `0x9804` Bomb Torizo (Escape `event 0x0E`) | Added standing **Varia Suit (`$EF07`)** at `(7,9)`, modified level `$FF8002` | **SKIP during Escape** (with `899 max HP`, Escape takes `~550–620 HP`, leaving `~280–350 HP` spare!) |
| `0xDC65` Dust Torizo | **CORRECTION:** Added PLM **`$EEEF`** at `(12,10)` inside shot-block box = **BONUS ICE BEAM (`$84:E189` -> `$88B0 $0002`, verified live: `beams: 0x1000 -> 0x1002`, `max_health` UNCHANGED!) — NOT an Energy Tank!** | **There are ONLY the 14 vanilla Energy Tanks in Super Norfair v1.1.** **SKIP touching `(12,10)`** in `0xDC65` (we already have Ice from Act 3); use Tourian Energy Recharge `0xDD2E` instead! |
| `0xDE23` Tourian Save Room | Removed Save Station (`$B76F`); changed level (`$CEB22F`) and enemy pop (`$A1:F26B`: 4× `$D87F` + 1× `$DD7F` Metroid) | Farming room next to MB if ever needed (unneeded with `0xDD2E` Recharge) |
| `0xDCB1` Big Boy (Baby Metroid) | `$A0:EEBF` (`3200 HP`, `40 dmg`), `$A9:EFC8` NOPed (`$7FFF` HP lock removed), custom vuln `$B4:F4BA`: **`0xFF` (freeze-only, 0 dmg)** for ALL Ice beam combos; `0x02` (`1×`) for Missiles/Supers; `0x00` immune to everything else. Killing sets **`event 0x14`** via `$A9:FB72`, which **disables Baby Rescue at Mother Brain** via `$A9:FB90`! | **Shoot once with Ice Beam** (even with Wave+Spazer+Plasma!) -> freezes Baby safely for 400f at **0 damage** (`event 0x14 = False`), giving a free Baby Skip! **NEVER hit with Missiles/Supers.** |

**All 9 Energy Recharge Stations in Super Norfair v1.1:**
- `0x9F64` Blue Brinstar (`1.3 E/s`), `0xA07B` Pink Brinstar (`2.25 E/s`), `0xA618` Red Brinstar Sloaters (`2.5 E/s`), `0xA641` Kraid (`5.0 E/s`, off `0xA56B`), `0xB026` Upper Norfair (`10 E/s`, off `0xAFCE` / `0xAFFB`), `0xB305` Lower Norfair (`20 E/s`, off `0xB6C1` Screw Attack — off main path), `0xD9D4` Maridia (`15 E/s`, off `0xD72A` Colosseum -> `0xD81A`), `0xDD2E` Tourian (`20 E/s`, off `0xDCFF` Seaweed — right before Mother Brain!), `0xE06B` Ceres.

### 1.6 0-Energy Shinesparks, Spazer+Plasma Stacking, Boss Stats, and Fast Item Boxes

- **0-Energy Shinesparks (`$90:D0CE/D0FD/D129` NOPed, `$90:D2BE` `0x1E -> 0x00`):** Verified live at `E = 5` — shinesparks cost **0 energy** and work at any `E >= 1`.
- **Spazer + Plasma Stacking (`$84:88C9`, `$82:B068`, `$90:F63A/F652`, `$93:F61D`):**
  - Mutual exclusion is removed so Spazer stays equipped when Plasma is picked up (zero pause menu needed).
  - `$90:F652` strips Spazer bit `0x04` on projectile spawn -> projectile becomes clean **`Plasma+Ice+Wave` (`0x800B` / `0x901B`)**, dealing **`300` uncharged / `900` charged** (verified live; NOT 3× Plasma!), with `$93:F61D` drawing dual offset Plasma sprites.
  - **Consequence:** Spazer is valuable for **pre-Plasma DPS** (`Ridley` & `Botwoon`: Charge+Spazer+Ice+Wave = `300 dmg` vs Charge+Ice+Wave = `180 dmg`, **+67% Charge DPS**), and requires zero unequipping after Plasma!
- **Boss Stats (`$A0`, `$B4`):** 100% vanilla HP, damage, and vulnerabilities (`Ridley 18,000/160` [Super `2×=600`, Missile `100`, PB `200`, Wave SBA `1,200/PB`, Charge+SIW `300`], `Botwoon 3,000/120`, `Draygon 6,000/160`, `Phantoon 2,500/40` [Charge+PIW `900` -> 3 shots, 0 enrage!], `Kraid 1,000/20`, `MB1 3,000`, `MB2 18,000`, `MB3 36,000`). Note all bosses except Kraid have `0x80` on uncharged beams (immune to uncharged beams; only Charged shots, Missiles, Supers, PBs/SBAs deal damage).
- **Item Message Boxes (`$84:88DF..8A14`):** Fast fanfare (`~71f` vs vanilla `360f`), **requires B press to dismiss** (`wait_sn_message`), 0 heat drain while open.

---

## 2. `retro_harness/fastcore` Compatibility (Rollout Speed)

**VERIFIED 100% COMPATIBLE AND BIT-EXACT ON 4 MiB SUPER NORFAIR v1.1!**

Tested via:
```bash
.venv/bin/python -m retro_harness.fastcore verify \
  --rom roms/SuperMetroid_SuperNorfair.sfc --idle-loop 808343 \
  row000_leave.state row020_leave.state row046_leave.state --frames 120
```
- Result: `OK: 120 frames identical [exact (bar 1B renderer flag)]` on all 3 states; `idle-loop passes skipped: cpu=770678 smp=116165 dsp_reads=0` (`$80:8343` is untouched in Super Norfair v1.1!).
- `make_super_norfair_env()` already attaches `env.rom_path = str(SUPER_NORFAIR_ROM.resolve())`, so `beam.py`, `tas_follow.py`, `race.py`, `combat/ridley.py`, and `SearchEnvFactory` **automatically run on `snes9x_fast_libretro.so` (~1,600 fps/core)** when `FASTCORE != 0`.
- Remember: always keep `RETRO_SM_MAX_JOBS=6` (or `<= 6`) on shared swarm runs, and always create a fresh stock `make_super_norfair_env()` for final loadless replay checks (never call `env.reset()` after `set_state()` on the same snes9x instance).

---

## 3. Fastest Viable Clean HELL RBO Route & Economy Budget (R46 → Credits)

### Key Strategic Routing Decisions (Quantified)

1. **Single Low-Heat Brinstar Stock Sweep FIRST (at R47), then ONE Upper/Lower Norfair Visit:**
   - At R46 (`0xA7DE`), Samus only has `E=77/299`, `S=1/5`, `PB=0/0` — cannot survive the Ice Beam loop (`~129 HP` one-way, `~243 HP` round-trip) or Cathedral→Speed (`~510 HP`) without climbing to Sloaters Recharge (`0xA618`) and getting Power Bombs anyway.
   - Doing ONE sweep through Red Tower + Green/Pink Brinstar (`2.0–2.5 E/s`, virtually zero heat stress!) collects **Alpha PB (+5PB, +5M)**, **Beta PB (+5PB)**, **Spore Spawn Super (+5S)**, **Pink Wave-Gate E-Tank (`0xA15B` via 1-Super Green Gate Glitch -> +100 HP)**, **Brinstar Reserve (+100R, +10M)**, **Etecoon E-Tank (+100 HP) + Etecoon Super (+5S)**, **Main Shaft PB (+5PB -> 15 PB unlocks Crystal Flash!)**, and **Spazer (`0xA447`)** — eliminating any second trip to Brinstar!
2. **TAKE Grapple Beam (via Crocomire):**
   - Crocomire (`0xA98D`) + Post-Croc PB (`0xAADE`) ALREADY give **Crocomire E-Tank (+100 HP, full heal -> `599 max HP`)** and **+5 PB (`20 max PB`)** right on the path; adding Grapple Beam (`0xAC2B`) costs only **~20–25s net**, and pays back **35–50s** on suitless Draygon (`15 E/s`: **10–12s, 0-ammo, ~180 HP Grapple electrocution kill** vs 50–65s / 800+ HP suitless underwater slog!) plus fast Mt. Everest / Turret Grapple Exit.
3. **Ridley First Strategy (`18,000 HP`, `20 E/s`, NO Mid-Fight Crystal Flash!):**
   - Enter Ridley with **`599/599 HP` + `200/200 R` (`732` Auto / `799` Manual HP)**, **`15 S`**, **`35–40 M`**, **`10+ PB`**, `Charge+Spazer+Ice+Wave`.
   - Use **`combat/ridley.py:play_ridley_search` Wave SBA (`0x1001`, 4–5 PBs = `4,800–6,000 dmg`) + 15 Supers (`9,000 dmg`) + Missiles (`3,000–4,000 dmg`) / Charge+Spazer (`0x1007`)**: kills Ridley in **~22–26s active (~34–38s total room = `~680–760 HP` heat minus `~100 HP` death drops = `~580–660 HP` net)** -> clears in **1 life with `+70..+150 HP` spare**, then immediately grabs **Ridley E-Tank (`0xB698` -> `699/699 HP` full heal)**!
   - On the LN exit, grab **LN Fireflea E-Tank (`0xB6EE` -> `799/799 HP` full heal)** (we already walk through `0xB6EE`; saves an exit CF and permanently boosts max HP for Maridia/Tourian/Escape!).
4. **Skip Gravity Suit (`0xCE40`), Skip WS E-Tank (`0xCC27`), Skip Empty Varia (`0xA6E2`), Skip Dust Torizo Ice (`0xDC65`), Skip Escape Varia (`0x9804`):**
   - With **8 E-Tanks (`899 max HP` after Botwoon E-Tank `0xD7E4`)**, we enter Mother Brain (`0xDD58`, `0 E/s`!) at **`~700–750/899 HP`** (`+100..+150 HP` above 600-dmg Suitless Rainbow Beam), Baby refills to **`899/899 HP`**, and Escape (`~480–560 HP` in Tourian `20 E/s` + `~25 HP` in Crateria `1.3 E/s`) finishes at Gunship with **`~300+ HP` spare**!

### Master E-Tank / Reserve / Ammo Progression Table

| Milestone | E-Tanks (`max_E`) | Reserves (`max_R`) | `max_M` | `max_S` | `max_PB` | New Major Items / Beams |
|---|---:|---:|---:|---:|---:|---|
| **R46 Baseline (`0xA7DE`)** | 2 (`299`) | 0 (`0`) | 15 | 5 | 0 | Morph, Bombs, Hi-Jump, Charge |
| **End Act 3A (Brinstar Sweep)** | 4 (`499`: +Etecoon, +WaveGate `0xA15B`) | 1 (`100`: +Brinstar) | 30 (+Alpha, +2×BrinRes) | 15 (+SporeSpawn, +Etecoon) | 15 (+Alpha, +Beta, +MainShaft) | **Spazer** (`0x1004`) |
| **End Act 3B (→ Act 4 `0xAF14`)** | **5 (`599`: +Crocomire)** | **2 (`200`: +Norfair)** | **40–45** (+Crumble `0xA8F8`, +`0xAA0E`, [opt `0xAC83`]) | **15** | **20** (+Post-Croc `0xAADE`) | **Ice, Grapple, Speed, Wave** (`items=0x7104`, `beams=0x1007`) |
| **End Act 4 (→ Act 5 `0xCEFB`)** | **7 (`799`: +Ridley, +Fireflea)** | 2 (`200`) | 40–45 | 15 | **25** (+Wasteland `0xB5D5`) | **Ridley #1 dead** |
| **End Act 5 (→ Act 6 `0x94FD`)** | **8 (`899`: +Botwoon `0xD7E4`)** | 2 (`200`) | 40–45 | 15 | 25 | **Draygon #2 dead, Space Jump (`0x7304`), Plasma (`0x100F`)** |
| **End Act 6 (→ Act 7 `0x962A`)** | 8 (`899`, skip WS E-Tank) | 2 (`200`) | 40–45 | 15 | 25 | **Phantoon #3 dead** (skip Gravity!) |
| **End Act 7 (→ Act 8 `0xDAAE`)** | 8 (`899`) | 2 (`200`) | 40–45 | 15 | 25 | **Kraid #4 dead** (skip `0xA6E2`), Gunship Full Refill |
| **Act 8 (MB → Escape → Credits)** | 8 (`899`, skip `0xDC65` Ice) | 2 (`200`) | 40–45 | 15 | 25 | **MB dead (`0 E/s`), Escape (skip `0x9804` Varia) → Credits!** |

---

### Act 3: Brinstar Stock Sweep + Upper Norfair Core (`@act3-norfair`)

**Start:** `row046_leave.state` in `0xA7DE` (`E=77/299, R=0/0, M=5/15, S=1/5, PB=0/0, items=0x1104, beams=0x1000`).
**Handoff to `@act4-ridley`:** Settled in **`0xAF14` (Lava Dive Room)** with **`E >= 500/599`, `R = 200/200` (AUTO), `M >= 35/40`, `S = 15/15`, `PB >= 18/20`, `items=0x7104`, `beams=0x1007`, `0/4` bosses, `$09EC=7`**.

#### Phase 3A: Red Tower & Brinstar Single Sweep (`2.0–2.5 E/s`)
1. `0xA7DE` Business Center → climb with Hi-Jump (harvest 1–2 Sova/Boyon `+20E` drops so `E >= 65` at elevator!) → `0xA6A1` Warehouse → `0xCF80 -> 0xCEFB -> 0xCF54` (`~32 HP` across 3 Maridia tunnel rooms) → `0xA408` Below Spazer → `0xA3DD` Bat → `0xA253` Red Tower → **`0xA618` Sloaters Energy Recharge (`299/299 HP`)**.
2. `0xA253 -> 0xA2F7` Hellway → `0xA322` Caterpillar → **`0xA3AE` Alpha PB** (open green door with our `1` Super -> **`+5 PB, +5 M` -> `10/20 M, 5/5 PB, 0/5 S`**) → `0xA322` → **`0xA37C` Beta PB** (`1 PB` yellow door -> **`+5 PB` -> `9/10 PB`**) → `0xA322 -> 0xA2F7 -> 0xA253` Red Tower.
3. `0xA253 -> 0x9FBA` Noob Bridge → `0x9E52` GHZ → `0x9D19` Big Pink:
   - **Spore Spawn Super:** `0x9D19 -> 0x9D9C` (red door, `5 M`) → `0x9DC7` Spore Spawn (fast kill via `combat/spore_spawn.py`) → **`0x9B5B` Spore Super (`+5 S` -> `5/10 S`)** → `0xA0A4 -> 0x9D19` Big Pink.
   - **Pink Wave-Gate E-Tank (`0xA15B`):** `0x9D19` (yellow PB door mid-right `(62,70)`, `1 PB`) → `0xA130` (climb left shaft with Hi-Jump, **1-Super Green Gate Glitch** left→right through `col 17` gate at `r04..08`, kill 2 Hoppers to unlock grey door) → **`0xA15B` E-Tank (`+100 max HP` -> `399/399 HP` FULL HEAL!)** → `0xA130 -> 0x9D19`. *(Fallback if GGG proves slow to build: skip `0xA15B` here and note `max_E=499` entering LN, or grab Waterway `0xA0D2` only if needed; GGG is strongly preferred as it saves ~70s and gives +100 max HP for Ridley & LN exit!)*
   - *(Optional: `0xA07B` Pink Energy Recharge if `E < 220`.)*
4. `0x9D19 -> 0x9CB3` Dachora → `0x9AD9` Green Brinstar Main Shaft:
   - **Brinstar Reserve + 2 Missiles:** `0x9AD9 -> 0x9BC8` Early Supers (already open!) → mockball under gate → **`0x9C07` Reserve Tank (`+100 R`) + 2 Missiles (`+10 M` -> `30 max M`)** → `0x9BC8 -> 0x9AD9`.
   - **Etecoon E-Tank + Super + Main Shaft PB:** `0x9AD9` drop to PB floor (`1 PB`, NO SFS clip needed!) → `0x9FE5` Beetom → **`0xA011` Etecoon E-Tank (`+100 max HP` -> `499/499 HP` FULL HEAL!)** → **`0xA051` Etecoon Super** (`1` Super green door -> **`+5 S` -> `15 max S`**) → `0xA011 -> 0x9AD9` → **`0x9AD9` self-door Main Shaft PB (`+5 PB` -> `15 max PB`, Crystal Flash unlocked!)**.
5. Return east: `0x9AD9 -> 0x9CB3 -> 0x9D19 -> 0x9E52 -> 0x9FBA -> 0xA253` Red Tower → **`0xA618` Sloaters Energy Recharge (`499/499 HP`)** → `0xA253 -> 0xA3DD -> 0xA408` → **`0xA447` Spazer Beam** (`1` Super green door, ~6s detour) → `0xA408 -> 0xCF54 -> 0xCEFB -> 0xCF80 -> 0xA6A1` Warehouse → `0xA7DE` Business Center.
   - *Target arriving in `0xA7DE`:* `E ~ 430/499`, `R = 0..100/100`, `M >= 25/30`, `S >= 12/15`, `PB >= 12/15`, `items=0x1104`, `beams=0x1004` (Charge+Spazer).

#### Phase 3B: Upper Norfair Single Sweep (`10.0 E/s`) → Lava Dive Entry (`0xAF14`)
1. **Ice Beam + Crumble Missile → UN Recharge (`0xB026`):**
   - `0xA7DE` (`1` Super green door) → `0xA815 -> 0xA75D -> 0xA8B9 ->` **`0xA890` Ice Beam** (`~130 HP`) → `0xA8B9 -> 0xA75D -> 0xA815` (`~100 HP`) → drop `0xA8F8` Crumble Shaft (grab hidden **`+5 M` -> `35 max M`**) → `0xA923` Crocomire Speedway → `0xAFCE` → **`0xB026` Upper Norfair Energy Recharge (`499/499 HP`)**. *(Total leg `~310 HP`, safe with `~120 HP` spare!)*
2. **Crocomire E-Tank + Post-Croc PB + Grapple Beam → UN Recharge (`0xB026`):**
   - `0xB026 -> 0xAFCE -> 0xA923` (`1` Super green floor door) → **`0xA98D` Crocomire** (Charge+Spazer+Supers, `~18s = 180 HP` -> immediately grab **Crocomire E-Tank -> `599/599 HP` FULL HEAL!!**) → `0xAA82 ->` **`0xAADE` Post-Croc PB (`+5 PB` -> `20 max PB`!)** → `0xAA82 -> 0xAB07 -> 0xAB8F` (optional `+5 M`) → **`0xAC2B` Grapple Beam** → return `0xAB8F -> 0xAB07 -> 0xAA82 -> 0xA98D -> 0xA923 -> 0xAFCE ->` **`0xB026` UN Energy Recharge (`599/599 HP`)**. *(Post-Croc+Grapple round trip `~320 HP` out of `599 HP`!)*
3. **Cathedral → Bubble Mountain → Speed Booster → Norfair Reserve → Wave Beam:**
   - `0xB026 -> 0xAFCE -> 0xA923 -> 0xAA0E` (grab **`+5 M` -> `40 max M`**, open 1-way gate from right) → `0xA7DE` Business Center (`E ~ 510/599`) → `0xA7B3` Cathedral Ent (`5 M` red door) → `0xA788` Cathedral (`1` Super) → `0xAFA3` Rising Tide → `0xACB3` Bubble Mountain (`E ~ 280/599`).
   - `0xACB3 -> 0xB07A` Bat Cave → `0xACF0` Speed Hall (`5 M` or `1 S` red door) → **`0xAD1B` Speed Booster** (`E ~ 90/599`, **0-energy shinesparks unlocked!**) → speed-boost back `0xACF0 -> 0xB07A -> 0xACB3` (`E ~ 40..70` -> do **1 quick Crystal Flash** in `0xACB3` or `0xB07A` at `E = 45..75`, OR if `E >= 120` run straight to `0xAC83 -> 0xAC5A`!).
   - **`0xACB3 -> 0xAC83 -> 0xAC5A` Norfair Reserve Tank (`+100 R` -> `200 max R`!** + grab visible Missile in `0xAC83` -> **`45 max M`**!).
   - `0xACB3` (top-right green door `1` Super) → `0xAD5E` Single Chamber → `0xADAD` Double Chamber (`1` Super) → **`0xADDE` Wave Beam** (`beams=0x1007`!) → `0xADAD -> 0xAD5E`.
4. **Prep for Lower Norfair (`0xAF14` Lava Dive):**
   - `0xAD5E -> 0xAE07` Spiky Platforms → `0xAE32` Volcano → `0xAE74` Kronic Boost (`1 PB` yellow door).
   - **Full-HP & Ammo Top-Off right before Lava Dive:** If `E < 500` or `R < 200` or `PB < 18` or `S < 15`:
     - Either do a 10s stop west through `0xAE74 -> 0xAFFB -> 0xB026` (**UN Energy Recharge -> `599/599 HP`**; Wave Beam opens the `0xAE74` green gate from either side!) and farm drops in `0xAE74`/Bubble/Business Missile Recharge `0xB0B4` if ammo low, OR trigger a Crystal Flash right in `0xAE74` (fills `599/599 HP` **AND** `200/200 R`!), then refill PB/S/M from Kronic/Volcano drops or `0xB0B4`? **Fastest:** keep `R = 200/200` filled via 1 CF in Bubble/Double Chamber + quick Bat Cave/Kronic drops, then hit `0xB026` (`599/599 HP`) → `0xAFFB -> 0xAE74 ->` **`0xAF14` (Lava Dive Room)**!

---

### Act 4: Lower Norfair (`20.0 E/s`) + Ridley Boss #1 + Exit (`@act4-ridley`)

**Entry:** Settled in **`0xAF14` (Lava Dive Room)** with `E >= 500/599`, `R = 200/200` (AUTO), `M >= 35/40`, `S = 15/15`, `PB >= 18/20`, `items=0x7104`, `beams=0x1007`, `0/4` bosses, `$09EC=7`.
**Handoff to `@act5-draygon`:** Settled in **`0xCEFB` (Glass Tunnel)** with `E >= 550/799` (7 E-Tanks), `R = 0..200/200`, `M >= 15/40`, `S >= 10/15`, `PB >= 4/25`, `items=0x7104`, `beams=0x1007`, **`ridley=True` ONLY**, `$09EC=7`.

| Leg | Rooms | Heat / Hazard Budget | Economy Actions |
|---|---|---|---|
| **4.1 Lava Dive → Main Hall** | `0xAF14` (10 E/s + 30 lava!) → `0xAF3F` LN Elev (20 E/s) → `0xB236` Main Hall → `0xB3A5` Fast Pillars → `0xB457` Pillar Room → `0xB4AD` Worst Room | `~160` (Lava Dive) + `110` (Elev) + `220` (Main Hall w/ 0-E spark!) + `144` + `80` + `268` = **`~982 HP`** | **CF #1** in `0xB457` Pillar Room or `0xB4AD` Worst Room / `0xB4E5` Amphitheatre (lay PB when `R==0` and `E in 75..98` -> heals to **`599/599 + 200/200 R`**! Spends `10M, 10S, 11PB`). |
| **4.2 Amphitheatre → Ridley Door** | `0xB4E5` Amphitheatre → `0xB585` Red Kihunter Shaft → **`0xB5D5` Wasteland (+5 PB -> `25 max PB`!)** → `0xB62B` Metal Pirates → `0xB482` Plowerhouse → `0xB37A` LN Farming | `280 + 400 + 360 + 222 + 108 + 167` = **`~1,537 HP`** (`~1,380` net after Metal Pirates `+E/+S` drops) | Grab **Wasteland PB (`0xB5D5`, +5 PB)**. Do **CF #2** in `0xB585` or `0xB5D5` (after Wasteland PB), then in **`0xB37A` LN Farming Room** top off `M/S/PB` from Puyos/Zebbos and do **CF #3** (or enter Ridley at full `599/599 + 200/200 R`, `15 S`, `35+ M`, `10+ PB`!). |
| **4.3 Ridley (Boss #1) + Ridley E-Tank** | **`0xB32E` Ridley (`18,000 HP`, `20 E/s`)** → **`0xB698` Ridley E-Tank** | `~34–38s` total room = **`~680–760 HP` heat** (`~580–660 HP` net after Ridley death drops) | **`combat/ridley.py:play_ridley_search` Wave SBA (`0x1001`, 4–5 PBs = 4,800–6,000 dmg) + 15 Supers (`9,000`) + Missiles/Charge+Spazer (`0x1007`)** -> 1-life kill with **ZERO mid-fight CF** (`599 + 133 Auto = 732 HP`)! Immediately enter **`0xB698` Ridley E-Tank (`699/699 HP` FULL HEAL!)**. |
| **4.4 Lower Norfair Exit → Glass Tunnel** | `0xB32E -> 0xB37A` (grab `+E/+PB/+S` drops!) → `0xB482 -> 0xB62B -> 0xB5D5 -> 0xB585` → **`0xB6EE` LN Fireflea E-Tank (`799/799 HP` FULL HEAL!)** → `0xB510` Spring Ball Maze → `0xB656` Three Musketeers → `0xAD5E` Single Chamber (`10 E/s`!) → `0xACB3` Bubble → `0xAF72` UN Farm → `0xB106` Frog Speedway (0-E spark!) → `0xB167` → `0xA7DE` Business → `0xA6A1` Warehouse → `0xCF80` East Tunnel → **`0xCEFB` Glass Tunnel** | `0xB698 -> 0xB6EE`: `~700 HP` (covered by `699` + `0xB37A` drops!). `0xB6EE` (`799/799`) → `0xAD5E`: `~380 HP` (`E~420` at `0xAD5E`). `0xAD5E -> 0xCEFB` (`10 E/s`, speed-boosted Frog Speedway): `~260 HP`! | **Fireflea E-Tank (`0xB6EE`)** eliminates an exit CF AND gives permanent **7th E-Tank (`799 max HP`)**. If arriving at `0xCEFB` with `E < 550` (or `S < 10`), quick 12s stop west to `0xA618` Sloaters Energy Recharge (and farm 1–2 Supers if needed) → return to `0xCEFB` at **`~750/799 HP`**. |

---

### Act 5: Suitless Maridia (`15.0 E/s`) + Draygon Boss #2 + Plasma (`@act5-draygon`)

**Entry:** Settled in **`0xCEFB` (Glass Tunnel)** (`E >= 550/799`, `M >= 15/40`, `S >= 10/15`, `PB >= 4/25`, `items=0x7104`, `beams=0x1007`, `ridley=True`).
**Handoff to `@act6-8-endgame`:** Settled in **`0x94FD` (East Ocean, `1.3 E/s`)** with **`E >= 400/899` (8 E-Tanks)**, `M >= 15/40`, `S >= 8/15`, `PB >= 2/25`, **`items=0x7304` (+Space Jump)**, **`beams=0x100F` (+Plasma, auto-stacked with Spazer!)**, **`ridley=True, draygon=True`**, `$09EC=7`.

| Leg | Rooms | Heat Budget (`15 E/s`) | Strategy & Economy Notes |
|---|---|---|---|
| **5.1 Glass → Botwoon + E-Tank** | `0xCEFB` (`1 PB` breaks glass) → `0xCFC9` Main Street → `0xD017` Fish Tank → `0xD0B9` Mt. Everest → `0xD1A3` Crab Shaft (`1 S`) → `0xD5A7` Aqueduct (`1 PB`) → `0xD617` Botwoon Hallway → **`0xD95E` Botwoon (`3,000 HP`)** → **`0xD7E4` Botwoon E-Tank** | Suitless transit `~30s` (`~450 HP`) + Botwoon `~16–18s` (`~250 HP`) = **`~700 HP`** (covered by `~750/799 HP` + Botwoon drops!) | Suitless navigation uses **Hi-Jump + Grapple** (Mt. Everest/Aqueduct) + morph/ice. Kill Botwoon fast with **10 Supers** (or 5 S + 5 Charge+Spazer), grab drops, immediately grab **`0xD7E4` Botwoon E-Tank (`899/899 HP` FULL HEAL — 8th E-Tank!)**. |
| **5.2 Draygon (Boss #2) + Space Jump** | `0xD7E4 -> 0xD913` Halfie Climb → `0xD72A` Colosseum (`1 S`) → *[optional `0xD81A -> 0xD9D4` Maridia Energy Recharge if `E < 550`]* → `0xD78F` Precious Room (`1 S`) → **`0xDA60` Draygon (`6,000 HP`)** → **`0xD9AA` Space Jump** → `0xDA60 -> 0xD78F -> 0xD72A` → **`0xD81A -> 0xD9D4` Maridia Energy Recharge (`899/899 HP`!)** | Halfie+Colosseum+Precious `~18s` (`270 HP`) + **Grapple Kill `~11s` (`165 HP`)** + Space Jump & Turret Grapple Exit `~14s` (`210 HP`) = **`~645 HP`** | **Suitless Grapple Electrocution Kill:** shoot 1 turret, get grabbed on cycle 1, grapple broken turret -> **0 ammo, ~10–12s kill!** Collect **Space Jump (`0xD9AA`)**, exit via Turret Grapple Jump (or Space Jump), refill to **`899/899 HP`** at `0xD9D4` right off dry Colosseum! |
| **5.3 Plasma Beam → Forgotten Highway** | `0xD72A -> 0xD913 -> 0xDA2B -> 0xD9FE -> 0xD5EC` (Sand/Spring-Ball exit) → `0xD340` Plasma Spark → `0xD387 -> 0xD27E ->` **`0xD2AA` Plasma Beam** (dry room, `15 E/s`!) → `0xD27E -> 0xD387 -> 0xD340` (top-right) → `0xD433 -> 0xD2D9` Thread the Needle → `0xD30B` Maridia Elevator → Forgotten Highway (`0x94CC -> 0x95A8 -> 0x957D -> 0x9552`, **`1.3 E/s` Crateria!**) → **`0x94FD` East Ocean** | Colosseum (`899/899`) → Plasma → `0xD30B` Elevator: `~30s` (`~450 HP`), arriving in Crateria at **`~450/899 HP`**! Highway (`1.3 E/s`): `~15 HP` | Clear Plasma Beam Pirates (`0xD2AA`) cleanly with Charge+Spazer+Wave/Supers; grabbing Plasma immediately gives **`0x100F` (`300/900 dmg` auto-stacked!)**. Forgotten Highway -> East Ocean is 100% open pre-Phantoon and exits `15 E/s` Maridia fast. |

---

### Acts 6–8: Wrecked Ship/Phantoon → Kraid → Tourian/MB/Escape/Credits (`@act6-8-endgame`)

**Entry:** Settled in **`0x94FD` (East Ocean)** (`E >= 400/899`, `M >= 15/40`, `S >= 8/15`, `PB >= 2/25`, `items=0x7304`, `beams=0x100F`, `ridley=True, draygon=True`, `$09EC=7`).

| Act / Leg | Rooms | Heat Budget | Strategy & Economy Notes |
|---|---|---|---|
| **Act 6: Wrecked Ship (`12 E/s`) + Phantoon (Boss #3)** | `0x94FD` (`1.3 E/s`) → `0xCBD5` Electric Death (`12 E/s`) → `0xCB8B` Spiky Death → `0xCD5C` Sponge Bath → `0xCAF6` WS Main → `0xCC6F` Basement (`1 S` Gadora) → **`0xCD13` Phantoon (`2,500 HP`)** → `0xCC6F -> 0xCAF6 -> 0xCA08` WS Entrance → `0x93FE` West Ocean (`1.3 E/s`) → `0x95FF` Moat (0-E spark!) → `0x948C` Kihunter → `0x962A` Red Elevator | WS back-entry to Phantoon `~14s` (`168 HP`) + Phantoon `~12–18s` (`144–216 HP`) + exit `~10s` (`120 HP`) = **`~430–500 HP`** (note: Phantoon drops `+100 HP`!) | **SKIP Gravity Suit (`0xCE40`) AND SKIP WS E-Tank (`0xCC27`)!** Kill Phantoon with **3 Charged Plasma+Ice+Wave shots (`900 × 3 = 2,700 dmg`, ZERO enrage, 0 ammo!)** (or 2 Charged `1,800` + 1 Super `600` + 1 Missile `100`). Collect Phantoon drops. If `E < 350` at `0x94FD`, detour to Crateria Landing Site Gunship? No — `E >= 400` + Phantoon drops easily covers `~450 HP`! |
| **Act 7: Kraid (`5 E/s`, Boss #4) → Gunship → Statues** | `0x962A -> 0xA322 -> 0xA2F7 -> 0xA253` (`2.5 E/s`) → `0xA3DD -> 0xA408 -> 0xCF54 -> 0xCEFB -> 0xCF80 -> 0xA6A1` Warehouse (`5 E/s`) → `0xA471` Zeela (`1 S`) → `0xA4DA` Kihunter → `0xA521` Baby Kraid → `0xA56B` Eye (`1 S`) → **`0xA59F` Kraid (`1,000 HP`)** → **SKIP EMPTY `0xA6E2`!** → backtrack to `0xA6A1 -> 0xA253 -> 0x962A -> 0x948C -> 0x95D4` → **`0x91F8` Landing Site (Gunship FULL REFILL!)** → `0x92FD -> 0x990D -> 0x99BD` (`1 S`) → `0xA5ED` → **`0xA66A` Statues** → `0xDAAE` Tourian Elev | Red+Warehouse+Kraid round trip (`2.5–5 E/s`, ~60s): `~220 HP` total (plus Kraid Recharge `0xA641` is right off `0xA56B` if ever needed!). Landing Site → Statues (`1.3 E/s`): `~35 HP`. | **Kraid Quick Kill:** 1 mouth-open (**4 Supers** or **1 Charged Plasma `900` + 1 Super `300`** -> `~15s`!). **Skip empty `0xA6E2`.** Hit **Landing Site Gunship (`0x91F8`)** for **FULL `899/899 HP`, `40–45 M`, `15 S`, `25 PB`** before Statues (`0xA66A`). |
| **Act 8A: Tourian (`20 E/s`) → Mother Brain** | `0xDAAE -> 0xDAE1 -> 0xDB31 -> 0xDB7D -> 0xDBCD` Metroids 1–4 → `0xDC19` Hopper → **`0xDC65` Dust Torizo (SKIP Ice Beam!)** → **`0xDCB1` Big Boy** → `0xDCFF` Seaweed → **`0xDD2E` Tourian Energy Recharge (`899/899 HP` FULL HEAL!)** → `0xDCFF -> 0xDDC4` Eye (`1 S`) → `0xDDF3` Rinka Shaft → **`0xDD58` Mother Brain** | Metroids 1–4 (`~35s` = `700 HP` heat, offset by `~250 HP` Metroid drops -> `~450 HP` net) + Hopper/Dust/BigBoy (`~10s` = `200 HP`) -> arrive at `0xDD2E` with `~200/899 HP` -> **FULL `899/899 HP`!** `0xDD2E -> 0xDD58`: `~10s = 200 HP` -> **enter MB at `~700/899 HP`!** | **Metroids 1–4:** Ice + Missiles/Supers (`combat/tourian/metroid_search.py`). **Dust Torizo (`0xDC65`):** sprint straight through (item at `(12,10)` is Ice Beam, NOT E-Tank!). **Big Boy (`0xDCB1`):** **1 Ice Beam shot freezes Baby Metroid safely at 0 dmg (`event 0x14=False`)** — NEVER use Missiles/Supers! **Tourian Recharge (`0xDD2E`):** mandatory 5s full heal so we enter `0xDD58` well above `601 HP`. |
| **Act 8B: Mother Brain (`0.0 E/s`!) → Escape (`20 E/s`) → Credits** | **`0xDD58` Mother Brain (`0 E/s`!)** → `0xDE4D` Escape 1 → `0xDE7A` Escape 2 → `0xDEA7` Escape 3 (0-E spark!) → `0xDEDE` Escape 4 (Space Jump!) → `0x96BA` Climb (`1.3 E/s`) → `0x92FD` Parlor (`1.3 E/s`, **SKIP Bomb Torizo Varia `0x9804`!**) → **`0x91F8` Landing Site Gunship** (`pose == 0x9B` -> `gs == 38`, `goal_phase: "ending_or_credits"`) | **MB (`0xDD58`): `0.0 E/s` heat!** Survive **600-dmg Suitless Rainbow Beam** (`E >= 601`, we enter at `~700/899 HP`!). Baby refills to **`899/899 HP`!** Escape 1–4 (`~24–28s` × `20 E/s` = `~480–560 HP`) + Crateria (`~25 HP`) = **`~505–585 HP`** -> board Gunship with **`~315–395 HP` spare!** | **MB1 (`3,000 HP`):** Zeb Skip + glass (6 hits) + 10 Supers (or Missiles). **MB2 (`18,000 HP`):** 20 Charged Plasma+Ice+Wave shots (`900 dmg` each!), stay `>= 601 HP`! **MB3 (`36,000 HP`):** Hyper Beam (`0 E/s`). **Escape:** Space Jump + 0-energy shinesparks straight to Gunship; skip `0x9804` Varia! |

---

## 4. Reusable Skills & Combat Modules Inventory

Workers should reuse/adapt existing reactive skills rather than writing from scratch, applying four Super Norfair adapters:
1. Replace vanilla 360f pickup waits with `super_metroid.routes.super_norfair_rbo.opening:wait_sn_message` (`~71f` B-press dismiss).
2. Raise `BeamSpec.max_damage` to cover HELL heat drain across the leg (`~dwell_s * region_rate + buffer`).
3. Ensure `env.rom_path` propagates to search workers (already done by `make_super_norfair_env()`).
4. Remember **Moonwalk is ON (`$09E4=1`)** and **Icon Cancel is ON (`$09E6=1`)** by default, and **Gravity Suit provides 0 damage reduction** (so suitless contact/heat budgets apply everywhere).

| Act | Target Area / Boss | Existing Modules to Reuse / Adapt | Key Functions & Adaptation Notes |
|---|---|---|---|
| **Act 3** | Red Tower / Alpha PB / Spazer | `routes/rooms/red_tower/{beam_climb,caterpillar_to_alpha_pb,red_stack,below_spazer_west}.py`, `routes/rooms/hellway.py`, `routes/rooms/spazer/{approach,collect,drop}.py`, `routes/rooms/wrecked_ship/alpha_pb_escape.py` | `play_prkd_red_ascent`, `play_hellway_east/west`, `play_caterpillar_descent`, `play_alpha_pb_collect_and_return`, `play_prkd_below_spazer_to_spazer`, `play_prkd_spazer_collect_return`, `play_spazer_top_to_west_fast` (adapt item boxes to `wait_sn_message` + Hi-Jump speedup). |
| **Act 3** | Brinstar Sweep (Spore Spawn, Etecoon, Main Shaft PB, Reserve) | `combat/spore_spawn.py`, `routes/super_norfair_rbo/brinstar.py`, `routes/rooms/brinstar/{early_supers,early_brinstar,pink_to_ghz,ghz_to_red}.py` | `play_spore_spawn_rollout` / `play_spore_spawn_fight`; `brinstar.py` ALREADY has `play_sn_beetom_to_etecoon`, `play_sn_etecoon_etank_to_super`, `play_sn_etecoon_super_pickup`, `play_sn_etecoon_to_main_shaft`, `play_sn_main_shaft_pb`, `play_sn_main_shaft_to_dachora`! |
| **Act 3** | Ice Beam Loop | `routes/rooms/ice/{business_to_gate,gate_to_acid,acid_to_snake,fast_route}.py` | `play_prkd_business_to_ice_gate`, `play_prkd_ice_gate_to_acid`, `play_ice_acid_to_snake_fast`, `play_ice_snake_to_ice_fast`, `play_ice_to_snake_fast`, `play_ice_snake_to_acid_fast`, `play_ice_acid_to_gate_mockball` (adapt `wait_sn_message` + drop to `0xA8F8`). |
| **Act 3** | Crocomire + Upper Norfair Core (Cathedral, Speed, Wave, Kronic) | `combat/crocomire.py`, `routes/rooms/norfair/{cathedral,rising_tide,_to_bat_cave_mid,to_speed,speed_return,lower_norfair_approach,business_climb,business_frog}.py`, `routes/rooms/wave/{bubble_to_single,single_to_double,double_to_wave,wave_to_double,double_to_single}.py` | `play_crocomire_fight`; `play_cathedral_entrance_fast`, `play_cathedral_fast`, `play_rising_tide_to_bubble`, `play_prkd_bubble_to_bat_cave`, `play_bat_cave_to_speed_fast`, `play_speed_hall_to_speed_room`, `play_prkd_speed_pickup_to_hall_fast`, `play_speed_hall_to_bat_cave`, `play_bubble_to_single_chamber_searched`, `play_single_to_double_searched`, `play_double_chamber_to_wave_skip_pack`, `play_wave_pickup_to_double_chamber`, `play_double_to_single_chamber_searched`, `play_single_chamber_to_spiky`, `play_spiky_platforms_to_volcano`, `play_volcano_to_kronic`, `play_prkd_kronic_boost_high_bomb`. |
| **Act 4** | Lower Norfair Inbound, Ridley, & Exit | `routes/rooms/norfair/{lower_norfair_approach,lower_norfair_gauntlet,prkd_gauntlet,prkd_escape,business_frog}.py`, `combat/metal_pirates.py`, `combat/ridley.py` | `play_prkd_lava_dive`, `play_ln_elevator_down`, `play_prkd_main_hall_east`, `play_prkd_fast_pillars_setup`, `play_prkd_pillar_room`, `play_prkd_worst_room`, `play_prkd_amphitheatre`, `play_prkd_red_kihunter`, `play_prkd_wasteland`, `play_metal_pirates_echo_room`, `play_prkd_plowerhouse`, `play_prkd_farming_to_ridley`; **`combat/ridley.py:play_ridley_search(..., exit_room=ROOM_RIDLEY_TANK, wave_only=True)`** (already supports Wave SBA + `rom_path` + Ridley E-Tank exit!); `prkd_escape.py:play_prkd_*_return` (add `0xB6EE` Fireflea E-Tank grab + CF helper). |
| **Act 5** | Suitless Maridia, Botwoon, Draygon, Plasma | `routes/rooms/maridia/{entry,main_street,halfie_climb,post_draygon,plasma_return,space_jump_run}.py`, `combat/botwoon.py`, `combat/draygon.py` | `play_prkd_tube_break_east`, `play_prkd_broken_tube_to_main_street`, `play_botwoon_stocked` / `play_botwoon_clean_fight_and_exit`, `play_draygon_clean_fight_and_exit` (adapt for suitless water physics + Grapple electrocution kill + `0xD9D4` recharge + Forgotten Highway exit!). |
| **Act 6** | Wrecked Ship + Phantoon | `routes/rooms/wrecked_ship/{ws_main,ws_basement,phantoon_fight,phantoon_leave,ws_entrance,west_ocean,moat,ocean_return}.py`, `combat/phantoon.py`, `combat/phantoon_doppler.py` | `play_ws_main_to_basement`, `play_ws_basement_fast_entry`, `play_phantoon_search_fight` / `play_phantoon_fast_exit` (adapt for 3-shot Charged Plasma+Ice+Wave kill!), `play_west_ocean_to_moat`, `play_moat_to_kihunter`, `play_prkd_kihunter_to_elevator`. |
| **Act 7** | Kraid + Statues | `routes/rooms/kraid/{to_kraid,from_kraid,varia_return}.py`, `combat/kraid.py`, `routes/rooms/tourian/entry.py` | `play_prkd_warehouse_to_zeela`, `play_prkd_zeela_to_kihunter`, `play_prkd_kihunter_to_baby_kraid`, `play_prkd_baby_kraid_to_eye`, `play_eye_to_kraid_searched`, **`play_kraid_adaptive_kill`** (exit WEST immediately after Kraid dies — skip `0xA6E2`!), `play_kraid_to_eye_searched`, `play_landing_site_gunship_refill`, `play_prkd_parlor_to_terminator`, `play_terminator_to_green_pirates`, `play_green_pirates_fast`, `play_statues_hallway_sprint`, `play_statues_room_to_tourian`. |
| **Act 8** | Tourian, Mother Brain, Escape → Credits | `routes/rooms/tourian/{entry,metroid_rooms,metroid_search,searched}.py`, `combat/mother_brain.py`, `combat/escape.py` | `play_tourian_first_room_direct`, `play_metroid_room_{1,2,3,4}_searched`, `play_hopper_room_searched`, `play_dust_torizo_searched` (skips `(12,10)` automatically!), `play_big_boy_skip` (add 1-shot Ice freeze on Baby!), `play_seaweed_to_recharge_searched`, `play_tourian_recharge_searched`, `play_eye_door_searched`, `play_rinka_shaft_direct`, `play_mother_brain_full_wide` (relax `VARIA_MASK` check in `check_mother_brain_phase12_entry` & raise `MB_MIN_SURVIVAL_HP` to `601` for suitless Rainbow Beam!), `play_tourian_escape_{one,two,three,four}_*`, `play_escape_{climb,parlor}_*`, `play_ship_launch_searched`. |

---

## 5. Post-Clear Speed-Shave Roadmap for Existing R0–R46 (`34,235f` / `569.65s`)

Do **NOT** re-run R0–R46 until the full power-on Credits tape is green. Once Credits is verified, R0–R46 has **~7,500–9,500f (~2.1–2.6 minutes)** of clean shaveable time:

| Rows | Current Frames | Target | Est. Savings | Root Cause & Concrete Fix |
|---|---:|---:|---:|---|
| **R33 Noob Bridge** (`0x9FBA -> 0xA253`) | `3,029f` | `~650f` | **`~2,380f` (~40s)** | Currently runs a hitless Cacatac bounce loop to farm Supers/HP because R31–32 exited at `E=10`. Taking Etecoon/Big Pink earlier OR cleaning R24/R31–32 HP leaks eliminates the bounce farm completely! |
| **R16–R17 Gunship Refill Detour** (`0x92FD -> 0x91F8 -> 0x92FD`) | `2,342f` | `0f` | **`~2,342f` (~39s)** | Caused by R10 grabbing only the Blue Brinstar Recharge Station (`99/99`) instead of grabbing the **hidden ceiling E-Tank in `0x9F64` (`(28,34)` -> `199/199 HP`)** OR shaving R11–15 Climb/Pit/Morph return by ~350f so Samus reaches Bomb Torizo directly with `E >= 45` (BT drops heal to `99/99`!). Note: `0x9F64` ceiling E-Tank is reachable without Bombs via wall-jump/shot blocks? Wait: `0x9F64` ceiling needs Bombs (`(28,34)` bomb/shot blocks? Check; even without it, entering BT at `E=40` with faster R11–15 skips the 2,342f Gunship detour completely!). |
| **R34–R35 Sloaters Refill Detour** (`0xA253 -> 0xA618 -> 0xA253`) | `1,191f` | `0f` (or defer) | **`~1,191f` (~20s)** | If we route Brinstar Etecoon E-Tank (`0xA011` -> `299/299 HP`) BEFORE crossing Noob Bridge (which we already visit in Act 3!), we cross Noob Bridge → Red Tower → Business Center → Hi-Jump with `E > 200`, skipping R34–35 Sloaters AND skipping the R43 Sova farm! |
| **R09–R10 Blue Brinstar Detour** (`0x9F11 -> 0x9F64 -> 0x9F11`) | `1,602f` | `~1,050f` | **`~550f` (~9s)** | Tighter Construction Zone climb + faster `0x9F64` missile/recharge line (keeping the `+5 M` & `99/99` refill that enables skipping R16–17 Gunship!). |
| **Movement Leaks vs PRKD WR/v17** (R02 Parlor `873f` vs `600f`, R14 Pit `656f` vs `443f`, R22 Alcatraz `828f` vs `589f`, R24 Green Pirates `708f` vs `536f`, R28 Early Supers `1,033f` vs `~820f` box-adj, R32 GHZ `1,050f` vs `680f`, R43–46 Hi-Jump `3,147f` vs `~2,500f` box-adj) | `8,295f` | `~6,300f` | **`~2,000f` (~33s)** | Tighten `BeamSpec` guides/speed weights, remove R32 Zebbo stall + R43 Sova stall once upstream HP is healthy, use `play_sn_*` fast lines. |
| **Total R0–R46 Shave Potential** | **`34,235f`** | **`~25,700f`** | **`~8,500f` (~2m 21s)** | Plus once we reorder Act 2 to include Etecoon/Main Shaft PB before Norfair #1, we save the entire R47 climb back from Business Center to Red Tower (`~3,500f` / `~58s` MORE!), totaling **`~3+ minutes` saved** on the post-clear speed pass! |
