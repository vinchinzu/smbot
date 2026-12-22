# PRKD v12 & v13 pass 4–5 working archive (2026-12-17 – 2026-12-19)

Archived from `docs/plan.md` after PRKD v13 pass 6 (`41:05.08` matched) was promoted.

### Start Here Next Session (Sub-41:00 `v13_pass6` -> Wave 4 to `< 40:22`)

1. **Quick Sub-41:00 Pass (`prkd_v13_pass6_rows`, projected `~40:56` matched, `~-750f` already mostly built):**
   - Fork `prkd_v13_pass5_rows` and reclaim the rows where `pass5` reused slow `pass4` tapes or missed a fast setup:
     - `R105` Double Chamber (`568f` → `515f` live mockball, `-53f`) & `R108` Volcano (`702f` → `631f` live, `-71f`) — omit `pass4` reuse on `R105`/`R108`.
     - `R128` Fireflea (`710f` → `594f` fused, `-116f`) & `R130` Three Musketeers (`1,200f` → `1,059f` live / single `-50` boost, `-141f`).
     - `R158` Botwoon (`1,584f` → `1,450f`, `-134f` live, or Wave-only `0x1001` SBA `~1,150–1,260f`, `-320..430f`!).
     - `R179` Parlor (`559f` → `360f`, `-199f` — preserve blue speed from `R178` entry `x=1229`) & `R202` Landing Site (`228f` → `167f`, `-61f` — fix `R201` exit pose so `R202` enters grounded).
2. **Wave 4 High-Leverage Tracks (`~2,831f` needed from `pass5` to `< 40:22.00`):**
   - **Track 1 — Zero-Tax `0x1001` Boss Suite (`R122` Ridley + `R158` Botwoon + `R163` Draygon, `~-700f` to `-1,000f`):**
     - Implement `0x1001` Wave SBA Ridley (`5` SBAs → `0x1007` finish → **free `0x1001` unequip during death explosion**; target `~3,800–3,950f` vs `4,248f` pass5, `-300..450f`), carrying `0x1001` directly into **1-cycle Wave SBA Botwoon** (`~1,150–1,260f`, `-320..430f`) and **2-swoop 2-PB Blue-Suit Draygon** (`~2,750–2,900f`, `-250..400f`, running through corpse for instant exit like `LtkdQ0GGi-M` `41.96s`).
   - **Track 2 — Early Economy Chain (`R031/R039/R045` → `R052 S≥2` `-226f` → PB Attic `-102f` → `R066` unlocked blue hatch `-130f` → `R095/R100` fast tiers `-200f`):** ~`-600f` coupled win. Note `R053` Phantoon WR (`40.97s`) had `-8.88s` luck vs 28-run median (`49.85s`) — prioritize `S≥4` exit stock (avoiding WR's `S=1` starvation cascade that cost WR `+6.0s` in `R068/R095/R100`) alongside fast-fast alignment.
   - **Track 3 — Pure Deterministic Tightening (`p90–p10 ≤ 1.0s` across 28 VODs):**
     - `R116` Amphitheatre (`+139f`, `±0.2s`), `R092` Cathedral Ent (`+97f`, `±0.4s`, +2 PB), `R074` Below Spazer (`+87f`, `±0.2s`), `R083` Business Center (`+83f`, `±0.3s`), `R096` Bat Cave (`+77f`, `±0.5s`), `R044` Alpha PB (`+71f`, `±0.1s`), `R070` Red Tower (`+65f`, `±1.0s`), `R132` Bubble (`+60f`, `±0.9s`), `R071` Skree (`+59f`, `±0.2s`), `R113` Fast Pillars (`+57f`, `±0.7s`), `R093` Cathedral (`+56f`, `±0.5s`), `R138` Zeela (`+56f`, `±0.9s`), `R079` Business Center (`+49f`, `±0.1s`), plus `R126` Wasteland (`+146f`), `R115` Worst Room (`+108f`), `R127` Red Kihunter (`+91f`).
   - **Track 4 — Live Drop-Timing, Boss-RNG Alignment & Clean Seed Scanning (with Any-Seed Robustness):**
     - **Live drop/phase timing (works on any seed):** Use rollout lookahead (`race.best_line` / pre-kill delay sweeps) to time shots, kills, and door entries for high-value drops (`R035`/`R039` M+E, `R045`/`R068` Cacatac Supers, `R053` Phantoon fast-fast + `S≥4` death drops, `R059` Zeb, `R092`/`R109` PBs) and favorable boss cycles (`R122` Ridley low 5-SBA, `R158` Botwoon downward dive, `R163` Draygon 2-swoop).
     - **Clean boot-seed scanning (`gs=4` file-select waits, zero RAM writes):** Scan candidate Clean boot seeds for peak PB runs (high-value early RNG + boss alignment), while keeping **any-seed robustness** as a hard requirement — every skill must clear from multiple natural bank entries (`--offsets 0,3,7,13` and cross-bank entry tests) and fall back cleanly when drops or boss phases diverge.
   - **Housekeeping:** Guard `make_search_env` in `R105`/`R108`/`R109` if nested inside fastcore `RolloutSession`; migrate legacy `env.em.set_state` probes in `prkd_return.py` (`R166`/`R167`) to fresh `make_search_env`.

*(Prior Wave 3 specialist banks on disk: `prkd_v13_w3_early_ph_rows`, `prkd_v13_w3_ice_esc_rows`, `prkd_v13_w3_wave_rows`, `prkd_v13_w3_r127_rows`, `prkd_v13_w3_kraid_rows`, `prkd_v13_w3_draygon_s3_rows`.)*

---

### Previous Plan Notes (2026-12-18)

Aim for the second target too. The [clock comparison](routes/PRKD_SUB_WR_PLAN.md#establish-the-clock-first)
explains why the published 40:22.010 starts earlier than our matched interval.
Exclude the ledger's 640 launch frames. A matched win alone cannot establish
a category record.

### Using the 14-VOD ShinyZeni parsed data (`zeni_ammo_ledger.csv`, `prkd_farm_atlas.md`, `bank zeni`)

All 14 downloaded ShinyZeni sub-41 Any% VODs are now parsed across **all 202 route rooms**
([`research/zeni_ammo_ledger.md`](research/zeni_ammo_ledger.md), `zeni_ammo_ledger.csv`) and wired into
[`routes/economy.py`](../routes/economy.py), [`splice/bank.py`](../splice/bank.py) (`bank zeni` + live `!GATE`
warnings on `bank chain`/`diff`), [`scripts/farm_atlas.py`](../scripts/farm_atlas.py) (`prkd_farm_atlas.md`,
including every drop `prkd_v12_pass3_rows` spawns and leaves behind across R12–R202), and [`review/vod_trace.py`](../review/vod_trace.py).

**What the 14-VOD data immediately separates:**

1. **Track A — Deterministic movement/trick losses (`+3,219f` across 76 rows with Zeni 14-run spread `≤1.0s`):**
   Zero guesswork — Zeni executes the exact same line on all 14 VODs. Use `splice bank zeni BANK --top 30` to get the fastest VOD timestamp (`vod_id@ts`), decode/trace via `review.vod_trace`, and race alternatives via `race.best_line`.
   - **Pure movement/execution (same stock, fast wins):** R116 Amphitheatre (`+147f`, ±0.2s, `9tjlsUxt__E@1265s`), R117 Red Kihunter (`+129f`, ±0.6s, `ImFCWj415j4@1288s`), R023 Pit Room (`+88f`, ±0.8s, `GigbkkRLxFM@236s`), R156 Aqueduct (`+82f`, ±0.2s, `2YkZrf-i4zU@1708s`), R140 Baby Kraid (`+82f`, ±0.4s, `0sm2rKllXGg@1587s`), R044 Alpha PB (`+81f`, ±0.1s, `9tjlsUxt__E@504s`), R054 Basement (`+76f`, ±0.1s, `-ip4LDwDpeo@672s`), R141 Kraid Eye Door (`+73f`, ±0.5s, `0sm2rKllXGg@1594s`), R170 Aqueduct (`+71f`, ±0.9s, `BrtygvDbT_A@1870s`), R152 Main Street (`+68f`, ±0.1s, `0sm2rKllXGg@1681s`), R101 Bubble Mountain (`+65f`, ±0.4s, `mfv4I90ZWL4@1121s`), R055 WS Main Shaft (`+63f`, ±0.7s, `BrtygvDbT_A@662s`).
   - **Stock-gated deterministic rooms (unlock via Track B):** R052 Basement (`+211f`, ±0.6s, `S≥2`), R093 Cathedral (`+209f`, ±0.8s, `M≥4/S≥6`), R172 Mt. Everest (`+185f`, ±0.7s, `E≥88` crab spark), R083 Business Center (`+173f`, ±0.6s, skip Sova stop), R132 Bubble return (`+99f`, ±0.9s, 1 PB +20E/+1S in 13/13 runs), R074 Below Spazer (`+87f`, ±0.7s, `E≥30` Super drop), R082 Hi-Jump return (`+74f`, ±0.9s, PB return).
2. **Track B — Zero-extra-kill drops we ALREADY spawn and leave behind (`prkd_farm_atlas.md`, R12–R202 scan of `prkd_v12_pass3_rows`):**
   Before adding new farms, harvest the drops our own kills already create right beside Samus:
   - **R109 Kronic Boost:** **2 PBs** at `(362,488)` & `(434,544)` (f315–316) — Zeni takes `+2 PB` here in **13/14 runs**! Directly feeds R115/R117/R118.
   - **R142 Kraid:** `M, PB, E, S` left right next to Samus (`(157,356)` vs `(101,427)`).
   - **R161 & R165 Colosseum:** `3E + 1M` (R161) and `1S + 1E + 1M` (R165) right on the `y≈106` corridor!
   - **R163 Draygon:** **16 drops** (`2M, 5S, 2PB, 7E`) spawned at f2874 and left behind!
   - **R166 Halfie Climb:** `1E` at `(124,130)`; **R122 Ridley:** `M, 2S, 2E` beside Samus; **R134 Frog Speedway:** `6 PB`; **R146 Baby Kraid:** `PB, M, S`; **R068 Caterpillar:** `2 S`; **R066 Kihunter:** `2 PB`; **R092 Cathedral Entrance:** `1 PB`; **R059 West Ocean:** `1 M`; **R035 Early Supers:** `1 M`.
3. **Track C — 14/14 consistent Zeni route farms we currently skip (and the downstream cascades they unlock):**
   - **Early → Wrecked Ship (`R31–R68`):** R39 Green Hill (`14/14 +2M, 9/14 +15E`), R45 Caterpillar (`14/14 +1S`), R68 Caterpillar (`10/14 +2S`). Unlocks R52 Super-eye (`−211f`), healthy Phantoon, and PB Attic (`−182f`, leaving `S7` instead of `S2`!).
   - **Upper → Lower Norfair (`R80–R132`):** R92 Cathedral Entrance (`14/14 +2PB`), R109 Kronic Boost (`13/14 +2PB`), R121 LN Farming (`14/14 +4PB, +45E`), R123 LN Farming return (`14/14 +40E, 10/14 +1S`), R132 Bubble return (`13/13 +1S, 10/13 +20E`).
   - **Kraid → Maridia (`R140–R173`, `+1,740f` net gap!):** R148 Warehouse Zeela (`11/14 +4M`) + **R159 Botwoon E-Tank (`14/14 +156E, +6M`)** → Zeni enters Botwoon at `96/7/8/4` (`+548f` gap) and Draygon at **`272/15/3/5`** (firing 14 Missiles + 0 Supers instead of burning Supers, saving `+372f` Draygon + keeping `E≥88` for R172 Everest `+185f` and trimming R173 Red Fish `+203f`).

**Immediate execution order:**
1. **Finish `prkd_v12_pass4_rows` (quick proven win):** re-run R107 + chain R107–R202 (`--write --reuse-from prkd_v12_pass3_rows`), `check`, `assemble`, `audit`.
2. **Bank top Track A deterministic wins** (R152→R153 boost, R116–117 echo tighten, R156/R170 Aqueduct, R140–141 Kraid approach, R023 Pit, R054–55 WS) using `vod_trace` / decoded inputs + `race.best_line`.
3. **Run Track B/C supply experiments** starting with: (a) R109 left-behind PBs + R142/R159/R163 Maridia stock (`+1,740f` leverage!), and (b) R31–R39 → R58 Attic → R80–R93 Norfair Super continuity (continuing the live `180_s0` fork at −39f through R79).
4. **Complete `kpdr_v12_rows` (KPDR sub-hour track):** resume `splice bank chain kpdr_v12_rows 36 339 --write --jobs 12` (see KPDR section below).

### Why the current search misses routes

With donor reuse, [bank.chain](../splice/bank.py) can accept a working tape
and skip the skill. Even a fresh solve can lack the move we want (the stock
Attic has no PB opening). Replaying the old suffix measures compatibility.
A loss there leaves the value of a new route unknown. The two R58 trials
below both started at E120 and both **ended with four PBs**. Neither
demonstrates the proposed rich-entry, PB-spending, no-farm crossing.
Their +259f and +334f are results for those tapes only.

**Separate discovery from promotion.** Start with forked banks under
`scratch/` from `prkd_v12_pass3_rows`. Keep one bank per surviving prefix.
No inventory edits or transplanted room entries. Start manually with the
bank commands in [AGENTS](../AGENTS.md#commands).

1. At R39, R52, R53, R58 and R68 save the fastest prefix and distinct
   alternatives for high energy, door ammo, PB reserve and mixed stock.
   Start with up to six per boundary, including the control. Keep a second
   RNG or movement state when it changes a drop or opening. Save the exact
   exit state, tape, parent, cumulative frames, E/M/S/PB and capacities,
   door flags, pose, velocity, subpixels and RNG. Log damage, shots, kills,
   drops spawned and pickups separately. A net zero can hide a refill.
2. At each spending opportunity run **both** donor reuse and a fresh solve
   without `--reuse-from`. Give old and rich entries the same new moves and
   search budget. Try spending the surplus immediately, skipping a farm,
   changing a kill or door strategy, and carrying it forward. Log the first
   blocked move and its actual condition. A timeout calls for a new guide
   or more search. Keep the prefix available while that move is missing.
3. Report four totals from the same fork point through the same endpoint
   (old/new supply × existing/reworked continuation). Include every wait,
   detour and missed boost. Compare the best continuation for each supply.
   This reveals improvements the old stock could also use. Merge identical
   emulator states at lowest cost. For distinct states, pruning to the
   search budget is provisional. Archive the alternatives with their first
   untested use. Never assign a universal frame price per drop.
4. Extend promising combinations through R100, R130, R173 and boarding.
   These are diagnosis points. A deficit at R130 does not retire a line
   with an untested later use. When a refill erases an advantage, check
   what could have been spent **before** it and what still differs after.
   Promote only a faster continuous Clean run with bank checks, power-on
   proof and independent vanilla audit through credits, zero loads, RAM
   writes or deaths. Verify new skills on several natural entries.

### First search · buy options before Phantoon

| Real span | What to try | What to measure |
|---|---|---|
| R31–35 | From E199 M5 vary ledge, aim and cooldown before the first pirate. Keep partial boosts, a clean kill line and the fast three-hit control. Collect replacements in motion. | **R34 needs M5** for the direct red door. M2 after R31 can force a Zeela farm in [early_supers](../routes/kpdr/brinstar/early_supers.py). Compare through R35 including that cost. Try the flyer hit vs kill and take its Missile before the box. |
| R38–44 | Combine the Big Pink pack with one or two Geega kills, varying jump release and shot timing. Allow a hit that preserves speed. Try spending saved HP on the faster R44 contact. | R39 control E99 M5 S3. Track stock after R42's 32 damage and R44, including the cost of losing a spin jump. |
| R45–52 | Sweep Cacatac kills for one or two Supers, R47 for energy or PB, and R49/R51 spend. Try the S≥2 eye line and the Missile/PB line. | Compare R53 entries against 57/7/1/1. Seek E150+ **and** enough ammo for a fast kill. Retain lower-E, ammo-rich entries too. Check R47 PB placement for opening the return hatch early. |
| R53–57 | Vary the final shot from a pre-kill snapshot, scout actual clouds with `_scout_death_drops`, then route the collection and exit. Changing `drop_wait` alone missed these variants. | Retain the fast kill, high-E and ammo-rich exits through the R56 Super pack. Compare actual R58 entries to 120/8/8/4. Track whether extra drops replace farming or permit more attacks. |

### Decisive test · Attic through the return hatch

Replay of v12 pass 3 R58–66 on the ROM gave E185 → E175 after R60 →
E55 after the spikes. At R66 entry PB4 and WRAM `$D8B1 = $30` became PB3
and `$70` on exit. **The hatch starts locked.** The E45/PB2 shortcut in
[ocean_return](../routes/kpdr/wrecked_ship/ocean_return.py) also requires
bit `$40`. On the locked route, with at least two PBs left after laying,
the skill seeks energy below E50. With fewer PBs it seeks PB drops first.

For the current locked route, avoiding that energy search takes
`E58 exit + actual healing − intervening damage ≥ 50`. With 10 damage at
R60 and 120 at Bowling, that means **E180**, or **E160 with a collected
+20 at R59**. Avoiding the R60 hit lowers either by 10. Check survival
at each hit and stock through R79. These are skill choices, not game limits.

#### R58 trials from v12 pass 3 · 2026-12-18

[gravity_run](../routes/kpdr/wrecked_ship/gravity_run.py) now has
`attic_alternatives(env, exit_e=..., keep_pb=..., keep_s=...)`. Pass a
rollout at R58. Each result contains the label, buttons through settled
West Ocean and exit observation. Set E1 for no required healing, or test
E135/160/180. The opt-in profile target `play_prkd_attic_relaxed` picks
the fastest settled clear at E135/PB3. Keep the stock skill as a control.

The right turn works. At x1149 the PB lands on f18. Stand up during
cooldown, fire right on f59/70 and left on f83/105. Both robots reach
160 HP before the blast kills them on f145/147. Running into the first
robot during cooldown costs 60 HP. The two-shot opening also cleared from
`prkd_v6_rows` and `prkd_v9_p3_agy_rows` (1,097f and 1,081f).
Tapes and logs are local under `recordings/speed_benchmarks/prkd_v13/`.

| Fork from v12 pass 3 | R58 | Exit E/M/S/PB | R58–68 vs bank | R68 exit E/M/S/PB |
|---|---:|---|---:|---|
| `prkd_v13_attic_135_local_rows` · no PB | 1,001 | 145/4/1/4 | −53 | 15/4/1/2 |
| `prkd_v13_attic_135_s4_rows` · PB, four shots | 1,051 | 150/3/2/3 | even | 20/3/2/1 |
| `prkd_v13_attic_160_s0_rows` · no PB | 1,040 | 165/4/1/4 | −13 | 35/4/1/2 |
| `prkd_v13_attic_180_s0_rows` · no PB | 1,007 | 185/4/1/4 | −40 | 55/4/1/2 |

All four pass `bank check BANK --rows 58-68`. R59 needed a fresh 865f solve
on the E185 line (+5f). Elsewhere retime the v12 tape to the first
settled frame, including trimming R61 by 1–2f to preserve Bowling entry
speed. R66 replays its 648f tape even at E20. A fresh skill can still
farm. The fastest room alone can be unsafe (941f at E125 dies after
R60 damage and both spike hits).

#### R69 Hellway from the four forks · 2026-12-18

**Root cause of the miss was R68, not Hellway.** Samus waits in pose 138 at
Caterpillar x37 until the cap PB clears. The forks release her 2f later
than v12 (f764 vs f762). The banked R68 tape stops pressing B+L at f772,
one frame before v12's door. The forks still had 2f to run, and the idle
padding cut their speed at the door. They entered Hellway at velocity 0,
so the carried 1.94 momentum drained to zero by f5. Holding the last press
through the door (trap in AGENTS) restores v12's exact entry (x728.d,
momentum 2.c, velocity 0.b) at no cost. R68 lengths are unchanged
(937/937/937/936). The fix is stored in all four forks. The old pair is
backed up under `recordings/speed_benchmarks/prkd_v13/r69/backup/`
(script `r69/fix68.py`).

From the fixed entry the v12 331f tape replays on every fork, and the
stock skill also gets 331f. Wider or traced-guide searches gave 332–337f.
The slow entry had given 374f (stock), 368f (wider) and 345f (traced,
wider). One boost from E35 costs 387f to exit at E31.

`bank chain --reuse-from prkd_v12_pass3_rows --write`, R69–79, all four
`bank check --rows 58-79` clean:

| Fork | R69 exit E/M/S/PB | R69–79 vs v12 | Cum R58–79 | R79 exit E/M/S/PB |
|---|---|---:|---:|---|
| `180_s0` (E55) | 47/4/1/2 | +1 | **−39** | 47/4/0/1 (v12 47/1/1/1) |
| `135_s4` (PB) | 12/3/2/1 | +6 | +6 | 32/3/0/0 |
| `160_s0` (E35) | 27/4/1/2 | +341 | +328 | 52/4/0/1 |
| `135_local` (E15) | 7/4/1/2 | +577 | +524 | 67/4/0/1 |

E35 and E15 leave Hellway below E30, so R74's drop turns to Energy instead
of a Super. With S0, R79 Business Center then farms (1,276f and 1,511f vs
942f). Those two lines need an R74 that finds a Super at low E. They are
parked.

**Past R79 (dry chains, not written), both live lines run out of Supers.**
- E55: R80 +19, R81 **+117** (v12 tape missed and the fresh solve took
  873f; the exit M1/S0 differs from v12's, likely the Select-count trap),
  R82 +10, R83 −32 (no Super drop). By R91 it is +75 cumulative. R92 Cathedral
  Entrance stops on `could not select weapon 2` with S0.
- PB: R80 +40, then even through R92 (+46 cum). R93 Cathedral stops on
  `need >=1 Super for green exit door`.

**Next: find the missing Super for the one-Super exits before R92.** Try,
in order: an R83 Business Center Super drop on the E55 line (the PB line
got one there). Pass R80 without spending three Missiles, so R81's v12
tape keeps its Select count. Use the E55 line's extra Missiles to open
R92's red door instead of a Super. Compare through R101 before extending.
Keep working on the following alternatives in parallel.

- Cross each exit with R59 Zeb energy/M/S/PB or pass, R60 Waver shots and
  R62 moving shots or air morph into the hand. Sweep kill timing again on
  each entry. Test E160 + healing directly against E180 without it. If R47
  opened the hatch, verify the bit and try the blue descent. Otherwise try
  catching a Sciser drop during the blast. At R68 lay from the Cacatac side
  so the Super spawns by Samus. Compare through R68 before extending.
- If rich R58 entries cannot execute the opener, fix movement there. If
  the opener works but the return farms, trace the first missing pickup,
  damage or flag. If the savings disappear later, re-solve the first room
  that spends the stock differently and record which constraint remains.

### Where the rest of the time must come from

R31–100 loses 2,404f net against the room table. Matching that entire
stretch still leaves **2,500f** to cut for sub-40:22. Start later searches
from v12 entries while building the early routes, then solve them again
on the new arrivals. Count savings once on a single continuous tape.

| Span | Net vs matched video | Next combinations |
|---|---:|---|
| R69–100 (part of the early stretch) | Included above | Try spending HP before R80 refills it. Pair live Sova targeting (`R80_PB_SOVA_SKIP`, lay on R82) with PB carried from R66 or replaced at R92. Compare moving R83 Sova kills, no stop and stop. Try both Dessgeegas for +2 PB and preserve M for R93/95/96. Rebuild Bat Cave around moving pickups. |
| R101–121 | +647f | Carry no pack, R82 pack or R103 pack through Ridley. Include each box and detour. Give M20 capacity a new attack and farm-skip search. Test R115 climb with R116–117 echo, PB3 for that shaft and E100 for R118. Spend before the R119 refill. |
| R122–141 | +1,194f | Sweep Ridley kill and pickup paths for a faster escape. Rebuild R126–130 together with the resources they actually receive. |
| R142–173 | +1,740f | Start a second supply search at R146. Keep S7 as control, trace spend through Botwoon (+548f), Draygon (+372f), R165 and the R172 spark (E88). Re-solve boss attacks, drops and R173 refill together. |
| R1–30 and R174–202 | −843f combined | Protect the lead. Test R179 and R191 with E65/S2 at R178 for the ship skip. Check boarding pose on the final tape. |

**Next action:** fork the control and bank the first R31–35 alternatives.
Report elapsed frames, pirate hits, M entering R34, Zeela farm time and
R35 exit stock. Carry the best distinct outcomes to Green Hill even if
the direct M5 route still wins on time.

Architecture decision: [ADR 0010](adr/0010-route-of-legs-compiled-to-a-tape.md).
The V5–V9 working notes are archived in
[`research/plan_v5_v9_archive.md`](research/plan_v5_v9_archive.md).

## PRKD v12 gaps · owner video review · 2026-12-17

The owner watched v12 pass 3 (41:43.72 at boarding, +5,142f vs the WR room
table) and listed what looks slow or wasteful. Each item below was checked
against `recordings/review/prkd_v12_pass3_clean/{prkd_wr.csv,telemetry.npz}`
and the 14-run Zeni ledger ([`research/zeni_ammo_ledger.md`](research/zeni_ammo_ledger.md),
rows 12–202 in the CSV). Ledger event times count from the door before the
room. R062's spike hits put that offset at about 3.4 s. The HUD also holds
during an item box, so a pickup shows about 400f late. Every item box here
costs 399–404 still frames.

The v13 search above supersedes the old order of work. Video with gap commentary: `prkd_v12/prkd_v12_pass3_clean_gaps.mp4`
(built by `gaps_broadcast.py`; cues in `…_gaps.md`).

Where the 5,142f goes, by stretch:

| Rows | vs WR | Main leaks |
|---|---:|---|
| R1–R30 | −485f | R23 Pit up +88 |
| R31–R53 | +169f | R52 eye door +211, R35 +112, R53 +55; R31/R39 are faster but cost 100 HP |
| R54–R79 | +1,016f | R58 Attic +182, R66 +169, R54–R57 +239, R70–R72 +162 |
| R80–R100 | +1,219f | R80 +243, R100 +260, R93 +209, R95 +183, R83 +173 |
| R101–R121 | +647f | R116 +147, R118 +138, R117 +129, R109 +121 |
| R122–R141 | +1,194f | R126 +345, R130 +225, R127 +172 |
| R142–R173 | +1,740f | R158 Botwoon +548, R163 Draygon +372, R172–R173 +388 |
| R174–R202 | −358f | R179 Parlor +213 (+149 vs v11b), R191 Big Boy +163 |

### What the owner saw, checked

| Row | Room | vs WR | What our run does | Zeni (14 runs) |
|---|---|---:|---|---|
| R062 | Bowling Alley | +54f → **0** | **Fixed in v12 pass 4 (2,492f = WR).** Was: lands standing on the hand at f368, crouch-morphs, grab f386. | Zeni's inputs, decoded from the VOD pad display, replay from our entry: grab f340, door at +52f after the ride. See "PRKD v12 pass 4". |
| R059 | West Ocean | −41f | Our Zeb kill drops a Missile at (632,680) on the path (f660–775). We run past it. | +20 E (5 E or a PB in other runs) from the same pipe. |
| R058 | Attic | +182f | Farms E120→185 with 6 Supers. **The PB line did not reach v12.** It was built, chained and lost: +259f (S4 kept) and +334f (exit E160) by R130. The code was reverted; the patch is kept (Attic section below). | Enters E162 with a PB at entry and no energy farm. |
| R039 | Green Hill Zone | −105f | TAS boosts: three hits, −40 HP, no drops. | 785f, −10 HP, +20 E and +1–2 M from Geega kills. |
| R035 | Early Supers | +112f | Kills the flyer first, so the Supers land at f507. The flyer's Missile drop lands 26 px away during the fanfare and despawns. | Takes 10 HP, grabs a Missile drop (≈f318), Supers ≈f330 and a longer exit. |
| R080 | Hi-Jump E-Tank Room | +243f | E-Tank at f21 (402f box). Kills the Sova, then stands about 80f at (311,187) for the gray-door flash (the "waiting"). | Skips the Sova; on the return it lays a PB early in R082 and takes 5 HP. |
| R082 | Hi-Jump E-Tank Room | +74f | Ball waits 45f for a bomb at (189,89). No Missile pack: it sits in the top-left screen, which our climb crosses at (65,86). | Spends 1 PB; no pack. KPDR and the Super Norfair run take it. |
| R079 | Business Center down | +49f | No farm. That is right here: at E47 a Sova kill rolls about 65% energy, and the E-Tank one room later refills to 299. | +20 E in 8/13 runs, which the tank then erases. |
| R083 | Business Center up | +173f | Stops to farm a Sova Super, 566f vs 393f. | Picks up +2 M (0–4) and +5 E while passing, 3.5 s. With E full, a Sova rolls 62% S and 38% M. |
| R092 | Cathedral Entrance | −5f | Kills one Dessgeega and leaves its PB at (374,400). Arrives M0. | Fires 3 Missiles at both Dessgeegas in the first second; both PBs are on the path (+2 PB, 14/14). Same room time. |
| R093 | Cathedral | +209f | 700f, no pickups, Supers the green door at f496. M0 forces the slow branch. | 491f, arrives M4 S6 (median), +5 E or +1 M at the door. |

## PRKD v12 pass 4 · Bowling Alley at WR pace · 2026-12-18

Bank `prkd_v12_pass4_rows`, forked from pass 3. R062 2,546f → **2,492f**,
the same as the WR room table. Chain log:
`recordings/speed_benchmarks/prkd_v12/chain_pass4_r063_202.log`.

Measured on the WR VOD against our render on the same events: fade-in,
the grab (aligned on the fixed 1,938f ride) and fade-out. Zeni grabs
340f after our entry frame. v12 grabbed at 386f; an air morph off v12's
own stair jump reached 364f. Zeni's room-timer overlay shows 38s50f RTA.

How Zeni does it (`gravity_run._BOWLING_WR_APPROACH`, decoded from the
pad history strip and tuned ±3f per press):
- Just before each spike landing, release Right and tap Left, then Up.
  Samus takes the 60 HP hit without the knockback flight. Our beam line
  held jump through the second hit, so the damage boost carried it to
  x926 at zero speed, too slow for the ball to reach the hand.
- Dash the spikes with shoulder pumps while invulnerable.
- Jump at f277, morph in mid-air as Down, jump only, Down. Jump stays
  held, so the ball keeps rising and floats into the palm. Right held
  between the Down presses cancels the morph. The first Down after a spin
  jump only aims down.
- Exit after the ride: dash left, jump and shoot the door, second hop.
  Door at +52f (old exit 57f).

The skill races the approach over entry offsets −6..+6 on rollouts. It
falls back to the beam when no offset grabs. From every bank's R062 entry
since v6 (E135–192) it grabs at 340f with offset 0. The v4, v5 and v7
entries miss and use the beam. `0x0A42 = E713` also reads during
knockback and death, so a grab check needs the hand box as well.

Chained a few rooms down only, as the owner asked. R063 is −14f because it
starts from Zeni's door hop. Through R068 the total is **−67f** with the
same exit economy (55/1/2/2). `bank check --rows 62-70` is clean. The same
run went on and wrote R069–R107 with v12 donors (R099 +3, R106 −6), then
was stopped at R108. R107 is a fresh solve at **+20f** and is not
checked. Before any proof, re-run R107 or take it from a donor. Resume
with `chain prkd_v12_pass4_rows 107 202 --write --reuse-from
prkd_v12_pass3_rows`, then `check`, `assemble` and the audit.

## PRKD v12 pass 3

Fork `prkd_v12_pass3_rows` for the next run. The matched time is 150,223f,
4,904f above the sub-40:22 target. See [STATUS](STATUS.md) for the proof.
Logs and tape live in `recordings/speed_benchmarks/prkd_v12/`.

- Keep the original R115 climb. Revisit the left wall with the R120–121
  crossing and compare through the Farming Room entry, then through credits.
- Preserve the R146 refill when testing new entries. Pass 1 reused a 448f
  Baby Kraid return with four Supers and stalled at R165 after Draygon.
  Pass 3 kept pass 1 through R145, solved R146 in 446f with seven Supers,
  then chained R147–202 with v11b, v10 and v9 donors. Pass 2 finished
  189f behind v11b on the ledger and was not promoted.
- Test a better R173 refill (+153f vs v11b) and R202 boarding (+29f).
  Compare against `diff_prkd_v12_pass3.log` and keep the ship skip.

## PRKD v12 · resources through Gravity · 2026-12-17

Owner (2026-12-17): rework v12 around resource management and better lines,
through Gravity first. Look ahead and wait for better drops, slow a room down
or kill enemies on the way when the chain pays for it (Green Hill's TAS
damage boosts save ~40f but cost 40 HP and every drop). Bank `prkd_v12_rows`
forked from `prkd_v11b_rows` and remains a donor through R130 only. Logs live under
`recordings/speed_benchmarks/prkd_v12/`.

Sub-41 matched is ≤147,599f, −2,987f from v11 pass 2 (150,586f matched,
41:49.77). Gap report: `recordings/review/prkd_v11_pass2_clean/prkd_wr.{md,csv}`.

### Ridley and return · v12 working bank

Keep v11b through R115. From its real exit, echo v2 wins through Ridley.
Keep echo through R126. The shorter v9 Wasteland return saved 20f locally
but none of the tested R127 tapes connected. V8 inputs from the echo exit
clear R127–129. At R130, `prkd_v8_p1_rows` beats v11b from the same
entry (1,150f E65 vs 1,165f E61). Together these four rows save 242f
over echo and leave 19 more HP. See `v12_best.log` and `v12_diff.log`.

| Through | Cumulative vs v11b from R115 | Exit E/M/S/PB |
|---|---:|---|
| R120 Plowerhouse | −89f | 143/6/10/0 |
| R122 Ridley | −187f | 169/4/2/4 |
| R126 Wasteland return | −203f | 91/4/2/3 |
| R130 Three Musketeers | −404f | 65/4/2/3 |

R115–130 takes 16,596f against 17,000f. Continuous replay from R114 and
independent row replays matched through the R131 entry (RNG 0xC81A).
See `v12_continuous.log` and `v12_check.log`. Keep this
bank as a donor if the early resource work shifts the Lower Norfair entry.
A fresh R115 skill solve selects the locally faster left climb.

### The resource line through Gravity, record vs us

| After | WR E/M/S/PB | v11b E/M/S/PB | What the record does that we do not |
|---|---|---|---|
| R31 Green Pirates | 199/2/0/0 | 139/5/0/0 | 0 damage, three Missiles into the pirates (596f vs our 536f TAS line) |
| R35 Early Supers | 189/2/5/0 | 139/0/5/0 | +2 M drop at −10 HP, and 112f faster |
| R39 Green Hill | 189/9/3/0 | 99/5/3/0 | +10 E +2 M from kills, 785f vs our 680f (three hits) |
| R45 Caterpillar | 132/8/5/4 | 57/5/3/5 | +2 S from the Cacatacs, 1,225f vs 1,153f |
| R47 Kihunter | 152/8/5/1 | 57/5/3/3 | +20 E drop, two PBs spent |
| R52 Basement | 152/13/2/1 | 57/7/1/1 | one-Super eye, 558f vs 769f (we spend 3 M + 1 PB) |
| R53 Phantoon | 192/12/1/4 | 120/8/3/5 | enters at E152 vs our E57 |
| R58 Attic | 162/4/4/2 | 185/1/2/4 | spends 8 M 2 S 1 PB, no energy farm; 871f vs 1,053f |
| R63 Gravity | 52/7/4/2 | 55/1/2/4 | +20 E (R59) and +3 M (R60) drops on the way |

### Zeni ledger, 14 runs (2026-12-17)

[`research/zeni_ammo_ledger.md`](research/zeni_ammo_ledger.md) (`review/vod_ledger.py`)
has per-room spend, pickups and spread. Phantoon → Ridley, against v11 pass 2:

- All 14 take Cathedral Entrance's +2 PB and farm +3–4 PB in the Lower Norfair
  Farming Room; they enter Ridley with a median E237 M18 S9 PB5 (v11: E101 M4 S9 PB0).
- All 14 take the Double Chamber Missile pack (capacity 20). We skip it.
- Bat Cave (R100) gives +10 M even at 4.6–4.9s; +3–6 Supers go with 6.2–6.6s.
- Not yet done: which kill each pickup came from, and drops left to despawn.

### What the banks already show (measured 2026-12-17)

- **Phantoon and West Ocean both affect the Attic budget.** See the v13
  hatch replay above for the conditions on R66. From
  Phantoon at E120 (v11b) it farms Atomic energy with Supers: S8→2, M8→1,
  E120→185. v10 left Phantoon at E102 and its Attic left at E142 with S6;
  Bowling then left E22 and R66 farmed (+33f).
- **R83 varied with entry stock.** R83 Business Center took 395f
  from S4 (v10) and 566f from S2 (v11b: it farms a Sova Super). These entries also differ in RNG.
- **Phantoon drop fishing does nothing today.** `drop_wait` only reads kills
  the beam still holds; once every node has killed, the search returns. A
  300f wait returned the same kill as 60f. The 16 death drops do vary with
  the kill: reachable E~120 (f1,346), E~147 (f2,605), E~150 (f2,885).
- **Phantoon's exit sweep stops at E175 M5 S4 PB4.** Sweeping to capacity
  (199/15/5/5) took R053 to 2,811f (+91f) for +2 M; the cloud held no more
  energy.
- **Green Hill without a hit is too slow with our search.** Three
  `no_damage` beam stretches (shoot-and-run chords, kill and Missile
  rewards) reached the pillar at f639 vs the TAS line's f375 (+263f for
  40 HP), and the gate leg found no clean shot. Inserting one shot into the
  TAS tape kills the first Geega and takes +2 M, but stops the spin jump.
  The record does the room in 785f with +10 E +2 M: a technique we lack.
  Removed; revisit with the record's line from the VOD.

### Farm spots: every kill on the way (owner, 2026-12-17)

The route has no list of where it could farm, and its economy sits in
hard-coded thresholds. Start from the atlas:
[`research/prkd_farm_atlas.md`](research/prkd_farm_atlas.md). It is generated by
`scripts/farm_atlas.py` from the gap CSV and sm-json-data, and lists every enemy
in every route room with its drop table. It also lists where the record ends a
room with more than it brought in and we do not. Those are net gains: a drop
eaten by damage or a shot in the same room does not show (Bowling Alley).
Re-run the script after a new gap report.

`--bank prkd_v12_rows --rows 12-104` also replays each row and lists the drops
our own kills spawn and let despawn. Through R104 (2026-12-17):

- **R68 Caterpillar: two Supers.** The Hellway-cap PB kills both Cacatacs.
  Their Supers appear at (126,1139) and (177,1283) at f770, while Samus waits
  for the same blast at the door (24,1419). This is the record's "+2 S after
  Gravity". A beam from the lay, guided past the drops, cannot wait for the
  blast: 953f, S2 (bank 952f settled). A placed wait (`r68_grab.py`: beam
  from the lay at f634 to x160–200 y1260–1300, hold, beam to the door) took
  164f to reach the spot, after the drop had spawned. It missed the drop and
  ended at 1,306f with S3. The lay at (35,1241) is west of a wall. Next, try
  laying from the Cacatac side of the shaft, still within ~180 px above the
  cap at y≈1376, so Samus is already by the drop when the blast lands.
- **R66 Crateria Kihunter: two PBs.** Our PB kills both Scisers. Drops at
  (440,479) and (336,568), Samus 150–230 px below. The record takes one.
- **R92 Cathedral Entrance: a PB** at (374,400) (record +2 PB here).
- **R59 West Ocean: a Missile** at (632,680), on our path. Our tape kills
  the Zeb, then leaves the drop. **R35 Early Supers: a Missile** (record
  +2 M). R26, R58 Attic: a Missile and energy each.

Fishing the R59 Zeb for a Super (hold d, shoot, beam to the door): d=12 gives
944f with S3 against the bank's 877f with S2. That prices 18f better than the
bank, but 17f worse than the bank line re-searched from f560 (842f, −35f, not
banked). Retest each drop with the R58 alternatives.

Spots the record uses, through Gravity and just after it:

| Row | Room | Record | How (owner notes, VOD) | Our state |
|---|---|---|---|---|
| R45, R68 | Caterpillar Room | +2 S each | The two Cacatacs. A Cacatac drops a Super 101.6/102 unless Supers are full, so each kill is a Super. Owner: "two drops in Caterpillar after Gravity". | R68 kills both but misses their drops. R45 `take_super` netted +702f by R101 in 2026-12-15 because the Super was spent before Norfair. Re-test with the Attic priced by Supers. |
| R59 | West Ocean | +20 E | The Zeb pipe just before the exit door: fish the kill. | Probed on the v12 entry (`zeb_fish.py`: stand at x≈592, shoot as it rises, wait d frames first). Over d = 0–47: 25 energy, 10 Missile, 12 Super, 1 PB. Super at d = 8, 12, 17, 26–30; PB at d = 35. The drop lands at (632,673), on our path. Not wired into a skill yet. |
| R60 | Pancakes and Wavers | +3 M | Wavers and Choots: S24 M24 PB4 E48 of 102 each. | We hit two Wavers to 10 HP and kill none. |
| R62 | Bowling Alley | net 0 | Owner: Zeni shoots Missiles and charge shots on the path to fish drops. The Workrobots drop S2 M32 PB2 E64. The spikes hide any gain in the net figures. | Not tried. |
| R66 | Crateria Kihunter | +1 PB | Owner: picks up a drop for the extra PB. Sciser drops a PB 61.6/102, Kihunter 4/102. | Not tried. Our R66 branch spends a PB. |
| R47 | Crateria Kihunter | +20 E | Kihunter/Sciser energy | Not tried. |

Hard-coded economy gates that should become priced route data (rule 5), all
on the path from Phantoon to Norfair:

- Phantoon `min_exit_energy` 150 and `min_exit_missiles` 5
  (`combat/phantoon.py:770`). The fast exit stops at 175/5/4/4.
- Attic `exit_e = max(e0, 135)`, plus the 177/140 tiers and the `res_s` /
  `res_pb` floors (`gravity_run.py:_plan_prkd_attic_fast`). A priced
  version lost on the chain; see the Attic section below.
- R66 blue hatch: unlocked, PB≥2 and E≥45 (`ocean_return.py:460`).
- R52 Super eye at S≥2 (`ws_basement.py:319,444`). R45 Cacatac Super at E≥50.
- Norfair: Business Center `need = 3 + (M<5)`, Cathedral and Bubble/Bat
  M≥5 red-door branches (`business_to_gate.py:760`, `cathedral.py`,
  `_to_bat_cave_mid.py`). Also the PB≥2 checks at R118+.

### HP before Phantoon: R31 Green Pirates, 2026-12-17

We reach Phantoon at E57; the record arrives at E152. R31 alone costs us 60
HP: three pirate contacts at f74, f179 and f286 on the TAS line, 536f. The
record kills three pirates with Missiles, takes no damage and clears the room
in 596f. With full energy (E199) a pirate kill rolls no energy, so its drops
are Missiles and Supers.

- `terminator_descent.play_prkd_green_pirates_clean` (the R181 zigzag, not in
  the profile) finds no clean line from the v12 entry, so it falls back to
  the TAS line.
- The same zigzag with Missiles selected fires on a fixed phase. It spends
  all five Missiles, still takes 60 HP, and takes 683f.
- A `no_damage` beam guided by the TAS trace stalls on the second ledge
  (best y≈1257 by f400) and never reaches the door.
- Adding Missile shots to the TAS tape (`r31_inject2.py`: select Missiles
  at f, fire forward, down-diagonal or down on the first frame the cooldown
  allows, then cancel) removed no hit. That covered every start frame in the
  80f before each contact, and the TAS line keeps the cooldown busy with its
  own beam shots. The record's 596f line is a different path, not the TAS
  line with shots added.
- Next: trace the record's R31 from the VOD (where it fires and which ledge
  ends it drops off), then rebuild as a closed-loop skill. Include R34 door ammo in the
  comparison from R31 onward.

### R115 The Worst Room in the Game · 2026-12-17

The candidate `prkd_worst_replay_rows` forks the `prkd_echo_v2_rows` line.
R114–120 replay to their successor states. The left climb takes **959f**
against 983f in v11b and 884f in the ShinyZeni room table. It leaves
115/4/6/3 and RNG 0xB43C. Keep the record and echo banks intact.

ShinyZeni 40:22 (`NmMx9s-77Qo`, 20:34–20:45) and 40:37
(`GigbkkRLxFM`, 20:37–20:48) both turn back above the first platform,
bomb midair and climb the left wall. Our PB goes down at (103,1129)
on f111. The kick off the ceiling lip clears y=920 at f385. The short
landing and middle step take 63f and 64f. Searching from there through
the door takes 447f, saving 26f over splitting the climb at y=445.
The opening also cleared from v9 and v10 in 382f and v11 in 385f.

| Row | Echo v2 | Left climb | Change | Exit E/M/S/PB |
|---|---:|---:|---:|---|
| R115 Worst Room | 983 | 959 | −24 | 115/4/6/3 |
| R116 Amphitheatre | 1,101 | 1,105 | +4 | 115/4/6/3 |
| R117 Red Kihunter | 1,270 | 1,282 | +12 | 133/4/7/1 |
| R118 Wasteland | 1,165 | 1,165 | 0 | 83/4/6/0 |
| R119 Metal Pirates | 850 | 850 | 0 | 211/6/10/0 |
| R120 Plowerhouse | 359 | 359 | 0 | 142/6/10/0 |

R115–120 saves 8f against echo v2 and 97f against v11b. The old
Amphitheatre inputs failed. The first solve (`prkd_worst_left_rows`)
rolled two energy drops. Pricing the drops and probing the ramp every
4 pixels gave takeoff x=616, 13f jump, dash phase 4 in
`prkd_worst_super_rows`. The double kill now pays +18 HP and +1 Super.

The west run lost one input to lag near x=686. Both initial branches
missed the Kzan boost (+234f). Firing at x=699 and jumping at x=673
restored the 120f ledge run and 1,165f Wasteland in `prkd_worst_boost_rows`.
The replay candidate uses that exit and the original echo R119–120 inputs.
The separate R119–120 skill solve logs to `worst_boost_r118_r120.log`.

- Hold the left climb. Its 8f lead over echo became an 83f loss at R121
  (773 vs 682f) and 255f at Ridley (4,317 vs 4,145f). It left Ridley at
  136/4/1/5 against 169/4/2/4. Echo and v11b R121 tapes both failed with
  0–12 idle frames. Search the R120 exit and pillar crossing together
  before spending another full solve on Ridley. See `worst_replay_r121_r130.log`.
  In `prkd_worst_return_compare_rows`, the same v8 pass 1 R130 tape
  finished the left line at 17,079f, 483f behind v12 with 34/4/1/4.
  See `worst_compare.log` for continuous replay from R114.
- For the remaining 75f, test a higher bomb and an earlier unmorph onto
  the first left pillar. Compare the lip kick and middle landing together.
  Check the final sprint after clearing the pirate at x=150.

### Red Kihunter Shaft, ShinyZeni echo · 2026-12-17

Local fork `prkd_echo_v2_rows` from `prkd_v11b_rows`. R116–119 replay
matched all four successor RAM images. The record bank is unchanged.
See `recordings/speed_benchmarks/prkd_v12/red_echo_r116_r118.log`.

| Row | v11b | Echo | Change | Echo exit E/M/S/PB |
|---|---:|---:|---:|---|
| R116 Amphitheatre | 1,065 | 1,101 | +36 | 115/4/6/3 |
| R117 Red Kihunter | 1,400 | 1,270 | −130 | 134/4/7/1 |
| R118 Wasteland | 1,164 | 1,165 | +1 | 84/4/6/0 |
| R119 Metal Pirates | 848 | 850 | +2 | 212/6/10/0 |

ShinyZeni 40:22 (`NmMx9s-77Qo`, 21:06–21:10) turns **east** into
the platform lip. The downward echo kills the first two hunters.
Our R117 spends one HP at (91,409) on f156. Body HP reaches zero on
f228 and f240. The Super lands in inventory on f269, the +20 energy
on f379. First PB at (56,991) on f675, second at (367,1161) on f910.
Keep three PB entering the shaft for this line, including Wasteland's
floor. The record enters with four and leaves with two.

Next work

- Close the remaining 129f against 1,141f. The reference lays its PBs
  around f576 and f792. Work on the turn back through the second pickup
  and past hunter three. Splitting those turns cost 50 HP in one trial.
- The echo worked from v11b. The v10 and v11 ramp probes reached blue
  but missed the pair. R116 checks the handoff on a rollout and keeps the
  direct door available. Broaden the store and turn search for those entries.
- The echo re-chain in `red_echo_r119_r130.log` finished 69f ahead over
  R119–130, giving 162f saved over R116–130 against v11b. The old Metal Pirates buttons
  missed the exit. A fresh solve from E84/S6 kept 91f of the gain. Keep the Attic
  PB candidate for a comparison after R115's pirate drops are routed.

### Attic (R58) Power Bombs and pricing, 2026-12-17: both rejected

The Attic search had no Power Bomb macro, so it could never spend one the way
the record does. I added a PB macro, a 3-PB floor, the record's PB opening, and
plan choice by price. Both resulting lines lost on the chain. The code is
reverted (R58 reproduces 1,053f again). The patch is local:
`recordings/speed_benchmarks/prkd_v12/attic_pb_pricing.patch`.

| R58 line | R58 | Exit E/M/S/PB | R58→R104 | R58→R130 | Where it went |
|---|---|---|---|---|---|
| bank | 1,053f | 185/1/2/4 | – | – | – |
| PB macro keeps S4 | +165f | 185/0/4/4 | +20f | **+259f** | Norfair pays (R83 −121, R93 −96, R100 −64). R115 +103, R117 +130, R121/R126/R128 +138 give it back. M1 instead of M4 from there. |
| Priced pick, exit E160 | −26f | 160/1/2/4 | – | **+334f** | R66 farms at E50 (+136f, not the +33f assumed), R117 +145, R118 +235 |

The E160 trial paid 136f at R66. The old
opening failed every east plan's first leg, with about 50f crouched after
laying. Keep those observations as controls for v13. The trials did not
isolate the effects of energy, ammo, movement and RNG.

Earlier PRKD v11 working notes (pass 1 & pass 2): [`research/plan_prkd_v11_archive.md`](research/plan_prkd_v11_archive.md).

