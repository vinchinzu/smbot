# V8 (WIP): Plasma pickup to Ridley entrance

> **Status: WIP.** The V8 controllers (`r224`, `r227`, `r233`, `r235`, `r251`,
> `r268`) and V8 Ridley override (`r271`) pass fresh power-on replay and
> independent ROM audit through **r283** (`250,738f`, `−7,146f` / `−1:59.10` vs
> V7's `257,884f`; see the 2026-11-24 r271 section). V7 (`v7_fallback_credits`)
> remains the audited benchmark and is not renamed, relabelled or edited.
> `STATUS.md` is unchanged because only a power-on full-run replay changes it.

## Scope and stop boundary

- **Start:** the exact Plasma Beam pickup (beam bit `0x0008`) inside row 223,
  room `0xD2AA`, **abs frame 191,810** (row 223 starts at 191,504, so this is
  rel 306).
- **Stop:** the first settled Ridley room `0xB32E` after row 270
  (`game_state 8`, `door_transition 0`), **abs frame 236,166**. The room id
  changes at 235,989, and the door takes another 177f to settle.
- V7 and V8 use the same start and end. V8 builds with `--through-row 270` and
  never plays, implements or tunes the Ridley fight (row 271) or anything
  after it.
- Do not optimize before the pickup unless a brief setup is needed, and count
  its cost if so.

## V7 denominator (60 fps)

| Measure | Frames | Time |
|---|---:|---:|
| **Pickup → settled `0xB32E` (the comparison)** | **44,356** | **12:19.27** |
| V7 race split "Plasma → Ridley" (includes the fight) | 48,961 | 13:36.02 |
| Fight portion of that split (236,166 → 240,771) | 4,605 | 1:16.75 |

Sources: `recordings/speed_benchmarks/v7_fallback_credits_clean_splits.json`
(`plasma_beam` 191,810; `ridley` 240,771), the row ledger
`v7_fallback_credits_clean.json` (cumulative row frames equal absolute tape
frames, and the total 316,240 equals the ship frame), and
`v7_fallback_r270_clean.json` (`final_state.frame 236166`, `game_state 8`,
endpoint `5f860b2b7e22…`). Per-row machine-readable data:
[`v7_baseline_segment.json`](v7_baseline_segment.json). The rows sum to 44,356.

### Timed waypoints (elapsed since pickup)

| Id | Settled at | Row | Abs | Elapsed | Time |
|---|---|---:|---:|---:|---:|
| W1 | Plasma Tutorial `0xD27E` (Plasma Room exit) | 224 | 193,902 | 2,092 | 0:34.87 |
| W2 | Toilet Bowl `0xD408` (Plasma return done) | 227 | 197,094 | 5,284 | 1:28.07 |
| W3 | Warehouse Entrance `0xA6A1` (leave Maridia) | 235 | 202,746 | 10,936 | 3:02.27 |
| W4 | Main Hall `0xB236` (LN elevator) | 248 | 210,535 | 18,725 | 5:12.08 |
| W5 | Golden Torizo `0xB283` | 250 | 214,895 | 23,085 | 6:24.75 |
| W6 | Fast Ripper `0xB2DA` (GT, Screw, Supers, recharge done) | 257 | 222,361 | 30,551 | 8:29.18 |
| W7 | Red Kihunter Shaft `0xB585` (Amphitheatre exit) | 262 | 227,850 | 36,040 | 10:00.67 |
| W8 | Metal Pirates `0xB62B` (Wasteland exit) | 266 | 233,064 | 41,254 | 11:27.57 |
| W9 | **Ridley `0xB32E` (stop)** | 270 | 236,166 | 44,356 | 12:19.27 |

### V7 settled endpoint inventory (`0xB32E`)

`(216,134)`, pose 82, facing left, `E=278/399`, `R=0/0`, `M=24/25`,
`S=8/10`, `PB=0/5`, items `0x332D` (equipped = collected), beams equipped
`0x100B` / collected `0x100F`, boss bits `[4,1,4,1,3,0,1,0]`.

**V8 endpoint contract:** same room and door, same items and beams, and
`S >= 8` (the Ridley research opener needs 8–10 Supers). Report every
`E/M/S/PB` delta against V7. A V8 gain that arrives with fewer Supers or less
energy than V7 must say so in its result line, not only in a footnote.

## Ranked time losses from r224 (V7 frames)

Evidence tiers: **TAS** = synced trace on disk; **ledger** = fact read from
the V7 report; **projection** = playbook estimate; **hypothesis** = not
measured yet.

| Rank | Rows | V7 | Reference | Est. saving | Tier | Resource notes |
|---:|---|---:|---|---:|---|---|
| 1 | r223 tail + r224: Plasma Room exit to `0xD27E` | 2,092 (−35 HP) | `#4010M`: 850 after pickup, including the fanfare | ~1,000–1,240 | TAS | `#4010M` has Screw Attack and V7 does not. The 4 green pirates must die to charged Plasma+Wave+Ice (0 ammo), as the playbook describes. |
| 2 | r227: Plasma Spark Room to the bottom hatch, `0xD408` | 2,358 | No direct TAS (`#4010M` leaves by the top). Opus draft `play_plasma_spark_return` | ~1,000–1,400 | projection | Spends 1 Super on the hatch-pit Super block, as V7 does. |
| 3 | r263–r266: Red Kihunter Shaft → Fireflea → back → bomb descent → Wasteland | 5,214 (−137 HP) | No trace in this direction (`#3653M` covers only the r279 return) | unknown, possibly the largest LN item | hypothesis | r263+r264 is a 714f round trip with **no** energy change. Find out why it exists before anything else here. The HP lost here is farmed back at r268. |
| 4 | r261–r262: Worst Room + Amphitheatre | 3,349 (−105 HP) | none on disk | unmeasured | hypothesis | Space Jump traversal candidates |
| 5 | r235: Boyon Gate Hall | 1,603 (V5 1,085, **+518**) | V5 row | up to 518 | ledger | V7 reaches the gate with `S=0` because r227 spent its only Super, so the Sol override farms a Super drop. This makes the Super budget a cross-room lever between r227 and r235. |
| 6 | r225–r226: Tutorial + Kassiuz | 834 | `#4010M`: 237 + 344 = 581 | ~250 | TAS | 0 ammo |
| 7 | r247: Lava Dive | 1,233 (−50 HP) | none | unmeasured | hypothesis | Gravity + Space Jump owned |

**Frozen for this pass** (each one sets the Ridley entry inventory; changing
it changes the endpoint, not just the time): r230 Sol override, r244 Gamet
farm (`E 189→399`), r251 Golden Torizo Sol override, r254 GT Super
expansion, r256 Energy Recharge, and r268 Metal Pirates farm (`+130 HP`).
Leave all other rows as V7 tape.

## Starting setup from the Opus handoff

- Prefix rows 1–223 come from the audited `v7_plasma_fallback_r229_clean`. A
  V8 rule starting at row N takes rows 1..N−1 from this prefix.
- All V7 rules are inherited through `parent: v7_fallback_credits` in
  `policies/route_profiles/v8_plasma_ridley_wip.json`. Only r230, r235, r251
  and r268 fall inside the V8 window.
- Source tape for untouched rows: `master_tape_grapple_skip_v5_clean`. Its row
  229 is the same `Oasis direct to West Sand Hall` route (579f vs V7's 578f),
  so a V8 rule in rows 224–227 can rejoin the source at row 228 without a new
  r229 override.
- Opus draft in `routes/kpdr/maridia/post_draygon.py` (uncommitted,
  unregistered, unverified here):
  - `play_plasma_spark_return` is the r227 candidate.
  - `play_plasma_spark_ascent` (r220) and `play_kassiuz_climb` (r221) are
    before the pickup, so they are out of scope.
- V7 artifacts kept untouched as the reproducible benchmark:
  - `v7_fallback_credits_clean.{json,npz}` and `_splits.json`
  - replay and audit logs
  - `v7_fallback_r270_clean`, `v7_fallback_r283_clean` and
    `v7_plasma_fallback_r229_clean`
  - `policies/route_profiles/v7_fallback_credits.json`

## Original repro and first r227 experiment

Prefix every command with
`QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy`, and
set `SB=snes/super_metroid/recordings/speed_benchmarks`.

```bash
# 0. Concurrent-writer and tree check (blocked in the 2026-11-24 session)
git status --short && git diff --stat && ps aux | grep -E 'splice|retro|pytest'

# 1. Profile loads and inherits V7 (expect the 8 V7 rules, 0 V8 rules)
uv run python -m super_metroid.splice policy show v8_plasma_ridley_wip

# 2. Null V8 build through the stop row. It must equal V7 exactly:
#    236,166f, endpoint 5f860b2b7e22…. A mismatch is the first blocker.
uv run python -m super_metroid.splice policy build v8_plasma_ridley_wip \
  --source-stem $SB/master_tape_grapple_skip_v5_clean \
  --prefix-stem $SB/v7_plasma_fallback_r229_clean \
  --through-row 270 --max-delay 12 \
  --stem $SB/v8_plasma_ridley_wip_r270_clean

# 3. First V8 rule (r227). Register the skill
#    `maridia.plasma_spark_return` -> post_draygon.play_plasma_spark_return in
#    splice/route_policy.py SKILLS, and add this rule to the V8 profile:
#    {"rule_id":"plasma_spark_return_r227","start_row":227,"end_row":227,
#     "from_room":"0xD340","to_room":"0xD408","mode":"skill",
#     "target":"maridia.plasma_spark_return","follow_rows":3}
uv run python -m super_metroid.splice policy ab v8_plasma_ridley_wip plasma_spark_return_r227 \
  --source-stem $SB/v7_fallback_credits_clean --json

# 4. Rebuild through r270 with the rule, then read the W1..W9 waypoints and
#    the endpoint inventory from the new report, and compare against
#    v7_baseline_segment.json
uv run python -m super_metroid.splice policy build v8_plasma_ridley_wip \
  --source-stem $SB/master_tape_grapple_skip_v5_clean \
  --prefix-stem $SB/v7_plasma_fallback_r229_clean \
  --through-row 270 --max-delay 12 \
  --stem $SB/v8_plasma_ridley_wip_r270_clean
```

**Reuse check for each new room skill:** idle entry delays 0..12f, plus at
least two legal arrival variants (Super vs beam selected, and a ±1 Super or
±20 HP prefix). Each variant must chain into the unchanged successor row. Do
not disable or skip tests to hide a regression.

## Original work order

1. Run steps 0–2 above (read-only check, then the null V8 build that must
   equal V7).
2. r227: A/B the Opus `play_plasma_spark_return`. Record its frames, `E/S`
   at `0xD408`, and the r228–r235 join (watch r235's `S=0` farm).
3. r224: build a Plasma Room exit skill from `#4010M` (pirates die to
   charged Plasma+Wave+Ice, then run the exit) against the 2,092f target.
4. Explain the r263–r264 Fireflea round trip (714f, no resource change). If
   it is only a V5 tape artifact, cut it.
5. r225–r226 (~250f, TAS-backed), then r261–r262.

## Session log

- **2026-11-24 (session 1):** read-only analysis only.
  - **Blocker:** this session had no permission-approval surface. `git
    status`, `git diff`, `ps` and `uv run` were all auto-denied; only `jq`
    and `wc` ran. So nothing was built, replayed or tested, and concurrent
    writers could not be checked.
  - Banked: the V7 denominator and waypoints, the ranked loss table, the r229
    source-row check, and the V8 WIP profile.
  - **First blocker for the next session:** step 2 (the null V8 build must
    equal V7) has not been run.

### 2026-11-24 Codex — r227 single-Super hatch

The checkout started on `main` at `974c96d3` with the existing Opus and
Neon changes. No other game writer was visible in the tool's process
namespace. The room census reported all five original rows 224–228
`as_recorded`. The null build needed a scratch output name ending
`_clean`; it then reached r268 with the V7 row times through that point.

The original draft reached the hatch on a different saved arrival but
spent four Supers by tapping fire repeatedly. The candidate drops west
through the shaft, lines up at x109, jumps, aims down, and spends exactly
one Super on the green hatch from about y620. Holding Down through the
opening gives the same settled Toilet Bowl pose and coordinates as V7.

| Equivalent boundaries | V7 | Candidate | Saved at 60 fps |
|---|---:|---:|---:|
| r227, Plasma Spark entry → settled Toilet Bowl | 2,358f (39.30s) | 948f (15.80s) | 1,410f (23.50s) |
| Pickup → W2, including unchanged setup | 5,284f (1:28.07) | 3,874f (1:04.57) | 1,410f (23.50s) |
| Pickup → W3, including the r235 Boyon Super farm | 10,936f (3:02.27) | 9,525f (2:38.75) | 1,411f (23.52s) |

W2 is `0xD408 (109,93)`, pose 45, E135/399 (−85), M8/20, S0/5,
PB5/5. The controller uses zero restores. r228 joins in 384f with the
original buttons. The A/B followed r228–r236, including the original
1,603f Boyon Super farm from S0. At W3, E109/399 (−85), M8/20, S0/5,
PB5/5. Items 0x3325 and collected beams 0x100F match V7.

Scratch artifacts are under
`/home/v/.hermes/cache/scratch/sol-v8-plasma-ridley.fDzftzKX` (`OUT`).
These commands ran from the repository root with the headless variables
listed above, `UV_CACHE_DIR=/tmp/retro-v8-uv`, and
`PYTHONPATH="$PWD:$PWD/snes:$OUT"`.

```bash
uv run --no-sync python snes/super_metroid/scripts/tools/tape_census.py \
  --rows 224-228 --out "$OUT/census_224_228.json"
uv run --no-sync python "$OUT/probe_v8.py" seed > "$OUT/seed.log"
uv run --no-sync python "$OUT/probe_v8.py" tape 227
uv run --no-sync python "$OUT/probe_v8.py" skill 227
uv run --no-sync python "$OUT/check_v8.py" ab > "$OUT/r227_ab_initial.json"
```

`seed` replays the audited scoped V7 tape from power-on and only saves
scratch checkpoints. The A/B uses the existing policy harness with those
checkpoints. The single-Super tape is `r227_candidate_initial.npz`, and the frame
trace is `r227_initial.csv`.

### V7 null reproduction

The null build replayed from power-on through r270 in **236,166f**, with
zero state loads, RAM writes, or deaths. The tape digest was
`49aabeb7d245847d2276ead75f458b24c70145cd3d4cc56e6adf894f6d06beeb` and
the final snapshot SHA-256 was
`5f860b2b7e22fb6e66ae752580fa04273528c61213d6ee6a48056fcc99f4176e`.
The independent ROM audit matched both the snapshot and the settled
`0xB32E (216,134)` state, with E278, M24, S8 and PB0. The baseline tape
was shorter than the full V7 tape and ended at the first settled Ridley
entrance. The build ran against V8 before its rules were activated. Use
the parent profile for the same null reconstruction now.

```bash
uv run --no-sync python -m super_metroid.splice policy build v7_fallback_credits \
  --source-stem "$SB/master_tape_grapple_skip_v5_clean" \
  --prefix-stem "$SB/v7_plasma_fallback_r229_clean" \
  --through-row 270 --max-delay 12 --stem "$OUT/v8_null_r270_clean"
PYGLET_HEADLESS=true uv run --no-sync python \
  snes/super_metroid/scripts/tools/audit_master_tape.py \
  --stem "$OUT/v8_null_r270_clean" > "$OUT/null_audit_headless.log"
```

### Four-controller candidate

- **r224** clears all six pirates with Plasma, Wave and Ice, crosses the
  two open shafts with Space Jump, and leaves for the Tutorial Room.
  r225 and r226 join on the original inputs. The unchanged r225 now drops
  a Super, giving r227 S2 instead of S1. W1 loses 45 HP and two Missiles.
  The Missile deficit is gone by r226. The W1 calculation includes the
  unchanged 365f between the exact pickup and the r224 entry.
- **r227** brakes and shoots the Hiru on the bottom crossing before
  selecting the one hatch Super. On the V7 entry, this costs 4f and saves
  20 HP versus the first candidate. It clears in 952f, with
  `0xD408 (105,93)`, pose 45 and E155/M8/S0/PB5. r228 still takes 384f.
  The standalone r227 A/B retains V7's 1,603f r235 Super farm and saves
  1,407f through W3, with E129/M8/S0/PB5 there. In the four-controller
  chain r227 leaves one Super for Boyon.
- **r233** takes the same Crab Tunnel exit back into Crab Hole after
  turning immediately. The old trip went left to the closed gate and
  back, accidentally firing the carried Super on the new arrival. The
  turnback keeps it and settles at `0xD21C (39,139)`, pose 11, with
  E125/M8/S1/PB4. r234 still lands in East Tunnel. Its join collects a
  Power Bomb and restores the W3 stock to five.
- **r235** spends the carried Super on the gate from the standing
  up-aim pose, then steers over the sand shaft and drops into the lower
  Warehouse corridor. V5's 1,085f armed inputs also work on this entry.
  The reactive controller takes 876f. The V7 zero-Super fallback failed
  on the shifted r224 arrival before the r233 change. The active WIP
  rules therefore travel together. r236 joins with 2f of idle.

| Equivalent boundaries | V7 | Candidate | Saved at 60 fps |
|---|---:|---:|---:|
| r224 after the shared r223 tail | 1,727f (28.78s) | 1,163f (19.38s) | 564f (9.40s) |
| r227 | 2,358f (39.30s) | 952f (15.87s) | 1,406f (23.43s) |
| r233 | 981f (16.35s) | 213f (3.55s) | 768f (12.80s) |
| r235, including the gate shot and settle | 1,603f (26.72s) | 876f (14.60s) | 727f (12.12s) |
| Pickup → W1 | 2,092f (0:34.87) | 1,528f (0:25.47) | 564f (9.40s) |
| Pickup → W2 | 5,284f (1:28.07) | 3,314f (0:55.23) | 1,970f (32.83s) |
| Pickup → W3 | 10,936f (3:02.27) | 7,469f (2:04.48) | 3,467f (57.78s) |
| Pickup → W4 | 18,725f (5:12.08) | 15,260f (4:14.33) | 3,465f (57.75s) |
| Pickup → W5 | 23,085f (6:24.75) | 19,620f (5:27.00) | 3,465f (57.75s) |

| Settled waypoint | Candidate room, position, pose | E / M / S / PB | Delta from V7 |
|---|---|---|---|
| W1 | `0xD27E (216,139)`, pose 12 | 160 / 2 / 1 / 3 | −45 / −2 / 0 / 0 |
| W2 | `0xD408 (105,93)`, pose 45 | 125 / 8 / 1 / 3 | −95 / 0 / +1 / −2 |
| W3 | `0xA6A1 (39,139)`, pose 11 | 93 / 8 / 0 / 5 | −101 / 0 / 0 / 0 |
| W4 | `0xB236 (1152,65531)`, pose 155 | 276 / 20 / 4 / 4 | −50 / 0 / 0 / 0 |
| W5 | `0xB283 (39,139)`, pose 11 | 226 / 20 / 4 / 2 | −50 / 0 / 0 / 0 |

The four-rule build reaches W5 at absolute frame 211,430, with the same
entry door (`0x983A`), item bits `0x3325`, equipped beams `0x100B` and
collected beams `0x100F` as V7. The unchanged r244 farm recovered to
349/399, 50 HP below V7. The inherited r251 override does not reach
`0xB6C1` on this arrival. The first sampled position difference in the
inherited inputs is r251 frame 2,259. After all 3,437f the candidate is
at `0xB283 (475,395)`, E166, with GT at 1,800 HP. Idles 0–16f and
trims 1–16f failed on both the standalone r227 and the four-rule
arrivals. W6–W9 and Ridley arrival resources remain open. Start the next
session at the r250 leave to repair the GT join.

The V8 tape matches V7 byte-for-byte through frame 192,175, so the exact
Plasma pickup stays at 191,810. The bounded W5 tape SHA-256 is
`6ebd006c12cf336c5cf8bed29160de9641f3ab55222c194bcc1c32f80cb642ec`.

```bash
# Exact commands for the four-rule build and scratch reports
uv run --no-sync python "$OUT/build_v8.py" v8_combo_r270_clean \
  > "$OUT/combined_build.log" 2>&1
uv run --no-sync python "$OUT/build_v8.py" v8_combo_r235_clean --through-row 235 \
  > "$OUT/combined_r235_replay.log" 2>&1
uv run --no-sync python "$OUT/build_v8.py" v8_combo_r250_clean --through-row 250 \
  > "$OUT/combined_r250_bounded_replay.log" 2>&1
uv run --no-sync python "$OUT/inspect_chain.py" "$OUT/v8_combo_r235_clean" \
  --trace 235 --stop 236 > "$OUT/final_combo_inventory.log"
uv run --no-sync python -m super_metroid.splice chain --replay \
  --stem "$OUT/v8_combo_r270_clean" > "$OUT/combined_r250_replay.log" 2>&1
PYGLET_HEADLESS=true uv run --no-sync python \
  snes/super_metroid/scripts/tools/audit_master_tape.py \
  --stem "$OUT/v8_combo_r250_clean" > "$OUT/combined_r250_bounded_audit.log" 2>&1
uv run --no-sync python "$OUT/check_gt_join.py" v8_combo_r270_clean \
  > "$OUT/check_gt_combo_join.log"
uv run --no-sync python "$OUT/trace_gt_join.py" > "$OUT/trace_gt_join.log"

# Same profile and source using the public CLI, with a fresh scratch stem
uv run --no-sync python -m super_metroid.splice policy build v8_plasma_ridley_wip \
  --source-stem "$SB/v7_fallback_r270_clean" --through-row 270 --max-delay 12 \
  --stem "$OUT/v8_cli_r270_clean"
```

`v8_combo_r270_clean.{json,npz,state}` records the attempted r270 build.
The tape ends at r250 and the guarded replay matches the endpoint RAM.
The builder's snapshot after restoring the rejected r251 attempt had a
different digest from the loadless replay. The separately bounded W5
build, `v8_combo_r250_clean.{json,npz,state}`, has the same button
digest and the loadless snapshot digest
`db591855511c2f5da9329bd4809f588bb36aa69d7f8ee109b7189a9f8c9724c0`.
Its guarded replay and independent ROM audit both pass at 211,430f
with zero loads, RAM writes, or deaths.
`v8_combo_r235_clean.{json,npz,state}` is the separately bounded W3
build. It passes replay and independent ROM audit through r235. The
tests use the scoped V7 tape as the source so the original r229 buttons
and all untouched rows are available without a prefix splice.

### Reuse and tests

All four controllers passed from their natural candidate entries with
0–12f of legal idle and joined the next original row. The controller
times below exclude the optional entry idles.

| Row | Controller range | Original successor |
|---|---:|---:|
| 224 | 1,151–1,163f | r225 in 355f |
| 227 | 952–958f | r228 in 384f |
| 233 | 213f | r234 in 547–548f |
| 235 | 870–876f | r236 in 419f |

The r227 controller also passed all 0–12f idles on the V7 arrival
(E195/S1), the legal Super-selected V7 variant (four SELECT/release
frames, controller 955f), the new r224 chain entry (E165/S2), and the
historic Grapple Skip Red entry (E175/S4). Each spent one Super and
joined r228 in 384f. The historic pin is the r226 leave under
`clean_checkpoints/388db7b98671adb345109f5a7145b49efedb839a7df5536f8ea9ef93efe0e8d9/`.
The other three controllers also joined after entering with Super
selected via legal inputs and after loading their historical natural
entries from the same checkpoint series. The historic r224, r233 and
r235 entries respectively carried E200/S4, E175/S3 and E115/S2.

```bash
uv run --no-sync python "$OUT/check_v8.py" ab > "$OUT/r227_ab_floor.json"
uv run --no-sync python "$OUT/check_v8.py" variants > "$OUT/r227_variants_floor.jsonl"
for row in 224 227 233 235; do
  uv run --no-sync python "$OUT/verify_live_v8.py" "$row" > "$OUT/variants_r${row}_combo.jsonl"
done
for row in 224 233 235; do
  uv run --no-sync python "$OUT/verify_live_extra_v8.py" "$row" > "$OUT/variants_r${row}_extra.jsonl"
done
uv run --no-sync pytest tests/test_docs.py \
  snes/super_metroid/tests/test_speed_benchmark_and_policy.py -q
```

The policy and docs test run passed all 17 tests. No candidate tape
stepped the Ridley fight.

### Red Kihunter round-trip probe

The V7 round trip from r263–r264 preserves E286/M25/S9/PB2 and takes
714f. It moves Samus from the Amphitheatre arrival `(39,139)` to the
opposite hatch's `(216,139)` return, with left-facing running pose and
horizontal momentum. Those are the starting conditions for r265's
left jump onto the x148 bomb-block seat. Direct turnbacks and a
separate jump-to-seat bridge did not rejoin the original r265 inputs
in the bounded scratch probes. Keep the round trip until a direct
descent proves the Wasteland join and its resource budget.

```bash
uv run --no-sync python "$OUT/inspect_chain.py" "$SB/v7_fallback_r270_clean" \
  --start 251 --stop 267 --trace 265 > "$OUT/baseline_lower_norfair.log"
uv run --no-sync python "$OUT/try_kihunter_turn.py" > "$OUT/try_kihunter_turn.log"
uv run --no-sync python "$OUT/probe_kihunter_bridge.py" > "$OUT/probe_kihunter_bridge.log"
```

### 2026-11-24 — r251 Golden Torizo reactive Charged Plasma rework (`norfair.golden_torizo_clean`)

**ROM mechanics verified on `roms/SuperMetroid.sfc` (`0xEF7F`):**
- Enemy header `$A0:EF7F`: 13,500 HP, contact damage 160 (`40` with Gravity),
  vulnerability table `$B4:F0D6` (immune to all uncharged beams, Bombs, Power
  Bombs, Speed Booster, Shinespark, Screw Attack; `1.0x` Charged Beam = `900`
  with Plasma+Wave+Ice `0x100B`, `16` i-frames; `2.0x` Super Missile = `600`,
  `0` i-frames; `1.0x` Missile = `100`; `1.0x` Pseudo-Screw = `200`).
- Shot handler `$AA:D667` + facing check `$AA:D3A7`: when `$7E:7808 == 0` and
  `($0FB6 & 0x1000) == 0`, GT dodges Missiles (`$AA:D6D1`) and catches Super
  Missiles whenever `((gt_x - samus_x) ^ $0FB4) >= 0` (facing Samus). When
  `$7E:7808 != 0` (e.g., GT attack window `f=579..643`), GT takes full `600`
  Super damage (`inv=0`) and `100` Missile damage without catching/dodging.
- Charge counter `$0CD0` hits Charged Plasma threshold at exactly `60`, and
  does not increment while spinning (`movement_type == 3`). Breaking spin
  immediately with `L`/`R` keeps charge ticking every frame. Diagonal-up (`R`)
  Charged Plasma+Wave+Ice can also double-hit jumping GT `17f` apart (`1,800`
  damage from one shot) because GT's `16` i-frames expire before the slow
  accelerating piercing projectile leaves GT's `96` px tall hitbox.
- Drop tables `$B4:F404` / `$B4:F40A`: GT's eggs and `16` death drops
  (`0xF337`, spawning at `+392f` post-kill, `8f` before `e0_id -> 0`) drop
  Super Missiles (`50/255` death, `85/255` eggs) and Energy/Power Bombs.
  Note that r254's GT Super expansion adds `+5` to both `S` and `max_S` (it
  does **not** refill to max), so leaving r251 with `S = 5/5` is required to
  carry `S = 10/10` out of r254 and `S = 8/10` past r258 (`-1 S`) and r266
  (`-1 S`) toward the Ridley `S >= 8` contract.

**Strategy alternatives tested on the exact V8 r250 settled arrival (`0xB283 (39,139)`, abs `211,430`, `E226/M20/S4/PB2`, `beq=0x100B`, `rng=0xCAF7`):**

| Strategy | Hits | Kill frame | Settled `0xB6C1` | vs V7 (`3,437f`) | Leave `E / M / S / PB` | Notes |
|---|---|---:|---:|---:|---|---|
| Inherited V7 `sol_fallback_r251.npz` | — | N/A | FAIL | — | — | Ends at `(475,395)`, GT `1,800` HP; fails `0..16f` idles and `1..16f` trims |
| Synced TAS `#4010M` reverse GT skip | 0 | N/A | INCOMPATIBLE | — | — | Enters from right `0xB6C1` with Screw Attack; left entry grey-locks `0xB6C1` until GT dies |
| Reactive Pure Charged Plasma + Missile Tank (`M=25/25`) | `15C / 0S` | `2,141f` | `2,720f` | `-717f` (`-11.95s`) | `124 / 25/25 / 5/5 / 2` | Collects Missile Tank (`woke=700f`, `+543f` wake detour + fanfare); still fails `r268` with `E=162, M=24/25, S=8/10, PB=0/5` |
| Reactive 3-Super Opener (`f=579..631` `$7E:7808 != 0`) + Charged Plasma | `13C / 3S` | `1,591f` | `2,329f` | `-1,108f` (`-18.47s`) | `111 / 20/20 / 5/5 / 2` | Lands 3 uncaught `600`-dmg Supers (`S: 4->1`), then sweeps back to `S=5/5`; waiting for `f=579` forfeits the `f=536` pre-charged opener and adds drop-sweep time |
| Reactive Pure Charged Plasma (`stand_x=355`, `60..120`) | `15C / 0S` (1×`17f` dbl) | `1,508f` | `2,112f` | `-1,325f` (`-22.08s`) | `104 / 20/20 / 5/5 / 2` | `13/13` on `0..12f` delays (`2,112..2,233f`), lower min-HP (`E=24..229`) |
| 10-wide TAS beam search ceiling (`13C + 3S`, 2×`17f` dbl) | `13C / 3S` | `1,486f` | ~`2,061–2,095f` *(est., `S=3` at kill)* | ~`-1,342..-1,376f` | `101 / 20/20 / S3 at kill` | Non-reactive search ceiling (`~20–40f` ahead of reactive skill); still needs `+2 S` death drops to leave `S=5/5` |
| **Chosen RTA Skill: `norfair.golden_torizo_clean`** (`stand_x=335`, `65..125`) | **`15C / 0S`** | **`1,530f`** | **`2,105f`** | **`-1,332f` (`-22.20s`)** | **`136 / 20/20 / 5/5 / 2`** | **Zero restores; `0` Supers spent; `13/13` V8 `0..12f` delays (`2,096..2,363f`, `E=86..269`, `S=5/5` on all 13); `20/20` legal variants pass through W6** |

**Scoped integration on `main` (uncommitted):**
- `snes/super_metroid/combat/golden_torizo.py`: added `play_golden_torizo_clean_room` (direct pit drop waking GT at `f=157` while pre-charging, non-spin Charged Plasma+Wave+Ice fight, conditional death-drop sweep if `S < 5`, fastest right-hatch exit triggered on `e0_id == 0`).
- `snes/super_metroid/splice/route_policy.py`: registered `norfair.golden_torizo_clean`.
- `snes/super_metroid/policies/route_profiles/v8_plasma_ridley_wip.json`: added `golden_torizo_r251` (`mode: skill`, `target: norfair.golden_torizo_clean`, `follow_rows: 6`), overriding V7's inherited `sol_fallback_r251.npz`.
- `snes/super_metroid/tests/test_speed_benchmark_and_policy.py`: added unit assertions verifying `v8_plasma_ridley_wip` overrides `golden_torizo_r251` as a skill while `v7_fallback_credits` keeps its original override untouched.

**Five-controller chain results (V8 vs V7 from Plasma pickup abs `191,810`):**

| Boundary | V7 abs (elapsed) | V8 abs (elapsed) | Saved at 60 fps | V8 `E / M / S / PB` (Delta vs V7) | Status |
|---|---:|---:|---:|---|---|
| W5 `r250` (`0xB283` entry) | 214,895 (23,085) | 211,430 (19,620) | +3,465f (+57.75s) | `226 / 20/20 / 4/5 / 2` (`−50 / 0 / 0 / 0`) | Audited |
| `r251` (`0xB6C1` exit) | 218,332 (26,522) | 213,535 (21,725) | +4,797f (+79.95s) | `136 / 20/20 / 5/5 / 2` (`−195 / −5 / 0 / 0`) | Audited (`2,105f` vs `3,437f`, `+1,332f`) |
| **W6 `r257` (`0xB2DA`)** | 222,361 (30,551) | **217,562 (25,752)** | **+4,799f (+1:19.98)** | **`399 / 20/20 / 10/10 / 2` (`0 / −5 / 0 / 0`)** | **Power-on replay + ROM audit PASS** |
| **W7 `r262` (`0xB585`)** | 227,850 (36,040) | **223,054 (31,244)** | **+4,796f (+1:19.93)** | **`286 / 20/20 / 9/10 / 2` (`0 / −5 / 0 / 0`)** | **Power-on replay + ROM audit PASS** |
| **W8 `r266` (`0xB62B`)** | 233,064 (41,254) | **228,268 (36,458)** | **+4,796f (+1:19.93)** | **`149 / 19/20 / 8/10 / 0` (`0 / −5 / 0 / 0`)** | **Power-on replay + ROM audit PASS** |
| **Furthest verified `r267` (`0xB62B` entry)** | 233,214 (41,404) | **228,418 (36,608)** | **+4,796f (+1:19.93)** | **`149 / 19/20 / 8/10 / 0` (`0 / −5 / 0 / 0`)** | **Power-on replay + ROM audit PASS** |
| `r268..r270` (`W9` `0xB32E`) | 236,166 (44,356) | **BLOCKED at `r268`** | — | **UNVERIFIED** | Inherited static `sol_fallback_r268.npz` (`0/4` delay tolerance; fails even on V7 + `1f` idle) |

All 16 unchanged downstream rows `r252..r267` joined with `saved+idle:0` (zero idle/trim retiming needed). Items (`0x332D`), equipped/collected beams (`0x100B`/`0x100F`), boss bits (`[4,1,4,1,3,0,1,0]`), `E=149/399`, `S=8/10`, and `PB=0/5` at `r267` match V7 exactly; only `M` is `19/20` (`−5 / −5 max_M` vs V7 `24/25`) from skipping the `~550f` GT Missile Tank detour. Both bounded tapes match V7 byte-for-byte through `192,175f` (Plasma pickup unchanged at `191,810`) and match `v8_combo_r250_clean` byte-for-byte through `211,430f`.

**Verified scratch artifacts under `/home/v/.hermes/cache/scratch/sol-v8-plasma-ridley.fDzftzKX` (`OUT`):**
- `v8_gt_r257_clean.{json,npz,state}` (W6, `217,562f`, `state_loads=0`, `deaths=0`):
  - `tape_sha256`: `66a3c05795a52f8bfb7688dc19115775648d961df6a759257a28fd98b313395a`
  - `endpoint_sha256` (build = power-on replay = independent ROM audit): `80e9c0f69a900ee68262019da658fc77f1709a83a48622ba49f2d2379872e019`
- `v8_gt_r267_clean.{json,npz,state}` (furthest verified `r267`, `228,418f`, `state_loads=0`, `deaths=0`):
  - `tape_sha256`: `b421915d80d35825c46cde5f712b1d67e017430c7e78c4ca5c6a0d20238fcea9`
  - `endpoint_sha256` (build = power-on replay = independent ROM audit): `f49caebd14b4bc3d1c22cf4543d9e561505f7fb5c1745fd957c620275aa02179`
- `v8_gt_r270_attempt_clean.{json,npz,state}`: records the attempted `--through-row 270` build stopping cleanly at `r268` (`metal_pirates_r268`).
- `r251_gt_ab_v7.json`: official `policy ab v8_plasma_ridley_wip golden_torizo_r251` on V7 arrival (`PASS`, `2,110f` vs `3,437f`, `+1,327f` local / `+1,329f` net through `r257`, `E=399`, `S=10/10`, `PB=2/5`).
- `variants_r251_gt.jsonl`: `20/20` registered-skill reuse cases passing with `restores=0` and chaining through `r257` (`0xB2DA`, `E=399`):
  - V8 `0..12f` entry delays: `13/13` PASS, `2,096–2,363f`, leave `E=86–269`, `S=5/5` (`S=10/10` at W6).
  - Legal arrival variants: V8 Missile-selected (`2,197f`, `S=5/5`), V8 Super-selected (`2,099f`, `S=5/5`), V8 `−1 Super` (`S=3/5 -> 5/5`, `2,045f`), V8 `−2 Supers` (`S=2/5 -> 4/5`, `PB=3`, `2,365f`), V7 arrival `E276` (`2,110f`, `S=5/5`), V7 Super-selected (`2,096f`, `S=5/5`), Historic Grapple-Skip Red `E275/M25/S4` (`2,987f`, `S=4/5`).

```bash
# Reproducible verification commands (from repo root with headless env, UV_CACHE_DIR=/tmp/retro-v8-uv, PYTHONPATH="$PWD:$PWD/snes:$OUT")
uv run --no-sync pytest tests/test_docs.py \
  snes/super_metroid/tests/test_speed_benchmark_and_policy.py -q
uv run --no-sync python -m super_metroid.splice policy show v8_plasma_ridley_wip
uv run --no-sync python -m super_metroid.splice policy ab v8_plasma_ridley_wip golden_torizo_r251 \
  --source-stem "$SB/v7_fallback_r270_clean" --json > "$OUT/r251_gt_ab_v7.json"
uv run --no-sync python "$OUT/build_v8.py" v8_gt_r257_clean --through-row 257 > "$OUT/v8_gt_r257_build.log" 2>&1
PYGLET_HEADLESS=true uv run --no-sync python \
  snes/super_metroid/scripts/tools/audit_master_tape.py \
  --stem "$OUT/v8_gt_r257_clean" > "$OUT/v8_gt_r257_audit.log" 2>&1
uv run --no-sync python "$OUT/build_v8.py" v8_gt_r267_clean --through-row 267 > "$OUT/v8_gt_r267_build.log" 2>&1
PYGLET_HEADLESS=true uv run --no-sync python \
  snes/super_metroid/scripts/tools/audit_master_tape.py \
  --stem "$OUT/v8_gt_r267_clean" > "$OUT/v8_gt_r267_audit.log" 2>&1
```

**Superseded:** the r268 blocker below is closed by the next section.

### 2026-11-24 — r268 Metal Pirates reactive skill (`norfair.metal_pirates_clean`), power-on proven through settled r270

**Why the inherited override failed.** `sol_fallback_r268.npz` replayed from the V8 r267 arrival leaves both pirates alive (HP 300/900) at `(37,171)` with the door gate shut. The two traces `override_trace.csv` and `v7tape_trace.csv` in the scratch directory both used the V8 arrival and are not V7 evidence. The real V7 r267 state was rebuilt by replaying `v7_fallback_r270_clean` from power-on (180s). V7 kills the west pirate at r268 frame 729 and the east one at 1222, then climbs to the door.

**ROM facts (measured by branching shots from the V8 arrival; no TAS trace covers `0xB62B`, so none is cited):**
- Two Metal Pirates (id `0xF593`, 1,800 HP, header `$A0:F593`). They stay dormant until shot. A charged Plasma+Wave+Ice shot does 900 and an uncharged shot does 300, but only while a pirate shows a raised-arm sprite or is walking/jumping. A shot in any other state is deflected.
- East pirate (slot 1, x537): animation pointer `0xF352` starts a two-laser sequence. Windows open 29 and 62 frames after the start, and the arrival must land on that frame or the next. It repeats about every 126f and does not leap.
- West pirate (slot 0, x231): pointer `0xF3BA` starts a one-laser sequence (window at +29). It then leaps over Samus and patrols x231↔x425. A charged shot hits it anywhere in front while it walks or jumps. It guards at x425 while Samus is under 75px away, so Samus backs off.
- Flight of a charged shot is `6 + 0.186 * (d - 63)` frames (24f at d160, 17f at d123, 11f at d93). Release X for one frame when the frames-until-window equal `flight - 1`.
- Turning on the ground with X held only moonwalks (`moonwalk=1`), so the skill never turns. It stays facing west.
- The exit is the upper-left alcove, not the floor. PLM `0xC848` (block 578) gates it and only a beam shot removes it. V7 shoots X every other frame while climbing the x37 wall. Without shots the alcove is solid. Release A at about y126 to drift left into the door at about (20,118).

**Implementation** (all uncommitted): new `combat/metal_pirates.py` (`play_metal_pirates_clean_room`), skill `norfair.metal_pirates_clean` registered in `splice/route_policy.py`, `metal_pirates_r268` skill rule added to `policies/route_profiles/v8_plasma_ridley_wip.json` (overrides V7's static r268), and assertions plus a window-timing test added to `tests/test_speed_benchmark_and_policy.py`. The skill uses no restores, RAM writes, or ammo. It sweeps the death drops by walking over them and holds PLM `0xC848` shots to the climb only.

| Measure | V7 | V8 (this skill) |
|---|---:|---:|
| r268, entry → settled `0xB482` | 1,577f | 1,103f (−474f, −7.90s) |
| r268 + r269 + r270 | 2,952f | 2,479f |
| Stem, power-on → settled `0xB32E` | 236,166f | **230,897f (−5,269f, −1:27.82)** |
| Ridley entrance `0xB32E (216,134)` pose 82 | E278 / M24 / S8 / PB0 | **E303 / M19 / S9 / PB0** |

Deltas vs V7 at the Ridley entrance: **+25 E, −5 M, +1 S, 0 PB.** The Missile deficit comes from skipping the Golden Torizo Missile Tank detour in r251, not from r268. The same skill from the real V7 r267 state ends at M24, E303, S9. Ridley readiness: S9 meets the S≥8 requirement, and E is above V7. Items `0x332D`, beams `0x100F` are unchanged. r268 leaves with E304/M19/S10/PB0 and r270 spends one Super.

**Proof.** Public-CLI build `policy build v8_plasma_ridley_wip --source-stem $SB/v7_fallback_r270_clean --through-row 270 --max-delay 12`: `accepted=true`, `state_loads=0`, `ram_writes=0`, `deaths=0`, `endpoint_matches=true`. r269 and r270 joined unchanged with `saved+idle:0`. The independent ROM audit `audit_master_tape.py --stem …/v8_pirates_r270_clean` reported `RESULT PASS`, 230,897 frames, snapshot SHA-256 matching the build report. Hashes: tape `a39d113a8071153ed9b4d38757dce29e69aaaf3ad6b2ba97009d979d22266365`, endpoint `30f1316a14f90972d8198556b8a5264f832cab21fce6459a6ad185f1ef894c9d`. Nothing beyond r270 and no Ridley fight was run.

**Reuse.** 17/17 cases pass with 0 restores, each chained through the unchanged r269 and r270 (`saved+idle:0`): entry idles 0–12 (r268 1,093–1,103f), the real V7 arrival with and without a 7f idle, beam pre-selected, and a SELECT cycle. Every case ended at settled `0xB32E (216,134)` with E303/S9/PB0 (M19, or M24 on the V7 arrival). Shifted arrivals beyond these are untested: the controller keeps the `d=125` stand distance but has not been run from other energy, Super, or position states.

**Known fragility.** The window timing and ptr chains are measured on this ROM and RNG neighbourhood. A pirate in an unlisted guard/idle ptr would be treated as open and fire a wasted charge (60f), not fail. The skill raises `TimeoutError` if pirates are alive after 3,000f.

Scratch (`/home/v/.hermes/cache/scratch/sonnet-metal-pirates.3tk9YRvc`): `HANDOFF_SCRATCH.md`, `v8_pirates_r270_clean.{json,npz,state}`, `v7_r267.state`, `v7_r268_trace.csv`, `verify_skill.py`, `probe_*.py`.

```bash
uv run --no-sync python -m super_metroid.splice policy build v8_plasma_ridley_wip \
  --source-stem "$SB/v7_fallback_r270_clean" --through-row 270 --max-delay 12 \
  --stem "$OUT/v8_pirates_r270_clean"
uv run --no-sync python snes/super_metroid/scripts/tools/audit_master_tape.py --stem "$OUT/v8_pirates_r270_clean"
uv run --no-sync python "$OUT/verify_skill.py" all
uv run --no-sync pytest tests/test_docs.py snes/super_metroid/tests/test_speed_benchmark_and_policy.py -q
```

**Next:** W9 is reached. Pick the next ranked loss (r263–r266 Red Kihunter round trip, rank 3) or leave the stem as the V8 base for Ridley.

**Old note (closed):** replace the inherited static `r268` Metal Pirates override (`sol_fallback_r268.npz`, `0/4` static delay tolerance) with a reactive Metal Pirates controller (`0xB62B -> 0xB482`) from the audited `v8_gt_r267_clean.state` (`E149/M19/S8/PB0`) to verify through `r270` (`W9` settled Ridley entrance `0xB32E`, honoring `S >= 8`).

### 2026-11-24 — r271 Ridley rework (`v8_ridley_prechg_6S_pb5.npz`), power-on proven through settled r283

**Exact arrival provenance (regenerated from power-on):**
- Source audited V8 `r270` tape: `/home/v/.hermes/cache/scratch/sonnet-metal-pirates.3tk9YRvc/v8_pirates_r270_clean.{npz,json}` (`230,897f`, `tape_sha256 = a39d113a8071153ed9b4d38757dce29e69aaaf3ad6b2ba97009d979d22266365`).
- Regenerated arrival state (`v8_r270_arrival.state`, `102,857` bytes) under scratch `/home/v/.hermes/cache/scratch/neon-v8-ridley.44kTpLoo` (`OUT`): serialized emulator snapshot SHA-256 matches `30f1316a14f90972d8198556b8a5264f832cab21fce6459a6ad185f1ef894c9d` bit-for-bit.
- Settled arrival state: `0xB32E (216,134)`, pose `82`, `gs=8`, `door=0`, `E=303/399`, `R=0/0`, `M=19/20`, `S=9/10`, `PB=0/5`, `sel=0`, `items=0x332D/0x332D`, equipped beams `0x100B` (Charge+Ice+Wave+Plasma) / collected `0x100F`, `moonwalk=1` (`$09E4`), `rng=0x3110`, `e0_id=0xE17F`, `e0_ai=0xA35B`, `e0_hp=18000`.
- Baseline V7 arrival (`v7_r270_arrival.state`, rebuilt from `v7_fallback_r270_clean.npz` at `236,166f`): `E=278/399`, `M=24/25`, `S=8/10`, `PB=0/5`, `beams=0x100B/0x100F`.

**Inherited V7 fallback (`sol_fallback_r271.npz`, `4,972f` on V7) on exact V8 arrival:**
- **0/25 PASS** (`idle +0..12f` and `trim -1..12f`): every trial dies inside `0xB32E` without defeating Ridley or reaching `0xB698`.

**Downstream resource contract audited live on V7 `r272..r307` (before Gunship refill at `r307`):**
- `r272` (`0xB698` Ridley E-Tank): immediately restores health to `499/499` (so leaving `r271` with any `E > 0` suffices, while `$86:F136` requires avoiding low-energy mode before death drops spawn).
- `r278` (Wasteland return): spends **1 PB** and **2 Supers** (ceiling blocks).
- `r279` (Red Kihunter Shaft return with Item Cancel): spends **2 PBs** and cycles `SELECT` through `Missiles -> Supers -> Power Bombs`. If `S == 0` entering `r279`, the HUD skips Supers and breaks the unchanged Item-Cancel sequence — therefore **`r271` must exit with `S >= 3`** (leaving `S >= 1` after `r278`'s `-2 S`).
- `r284` (Bubble Mountain floor exit, reactive `norfair.bubble_floor_exit`): spends **1 PB** (`r271` must exit with `PB >= 4`, ideally **`PB == 5`** matching V7 so `r284` keeps full safety margin).
- `r298` (Skree Boost Room): spends **1 Super** (`+1 S` drop in `r295`); **0 Missiles** are required anywhere in `r272..r307`.

**ROM mechanics verified on `roms/SuperMetroid.sfc` (`0xE17F`):**
- Damage & weapon viability (`18,000 HP`, `PB=0` at arrival so Wave SBA is impossible): uncharged beams / Bombs / Screw Attack / Pseudo-Screw deal `0`; Super Missile (`2.0x`) deals `600` (`0` i-frames, `20f` cooldown `$0CCC`); Missile (`1.0x`) deals `100` (`0` i-frames, `10f` cooldown); Charged `0x100B` (Charge+Ice+Wave+Plasma) deals `900` (`16` i-frames, `$0CCC=30`, speed `4.74 px/f`, no double-hit); Charged `0x1007` (Spazer) deals `300` (`60` hits, far slower than spending `~279f` to legally equip Plasma via Pause Equipment Screen).
- Charge & physics: `$0CD0` hits Charged threshold at `60`, preserves across knockback (`mv=10/23`), and **freezes** in spin-jump (`mv=3`). With `moonwalk=1` (`$09E4`), ground `dir + X` while charging moonwalks instead of turning; non-spin jump (`mv=2`) turns in 1f without losing charge.
- Ridley AI & tail WRAM: `$A6:B335` checks `mv == 3` **before** `HP == 0`, so spinning blocks death transitions (`0xB321 -> 0xBAB7`); `$A6:B7B9` aborts Pogo when Samus jumps above `y < 352` and continues Pogo while grounded (`y >= 352`). All 7 tail segments reside in read-only WRAM at `$7E:202C + 0x14*i` (`i=0..6`, tip at `$7E:20A4`).
- Exact death-carry & 16-drop PRNG (`$80:8111`, `$88:B44E`, `$A6:C538/$C601/$D526/$A9:EF06`, `$A0:B9A5`, `$86:F106`): lava HDMA `$88:B44E` byte-swaps `$05E5` (`XBA`) every frame. Carry `0xC538` advances `$05E5` by `1 × (XBA -> sm_rng)` per frame while accelerating Ridley toward `(128, 328)` (`sim_c538_duration` matches observed `115f` carry bit-exactly). `0xC551 -> 0xC600` (`490f`, immune to Samus beam/jump) deterministically feeds `$A0:B9A5` (`predict_c551_drops`, verified 8/8 bit-exact against ROM). At `$86:F136..$F14B`, `E + R < 30` sets `$0E1A = 1` (100% energy drops, `0` PB/Super), `E + R >= 50` clears `$0E1A = 0`, and `[30, 49]` preserves previous `$0E1A` hysteresis; missile drop weight is binary (`M < max_M`, so `M = 19/20` and `M = 0/20` roll identically).
- Left exit door (`0xC848`) sits at `(24, 360)` on the dry left ledge `(16..46, 395)` — Samus must shoot at `y <= 398` (not from center floor `y = 411`) and Space-Jump over the `x = 48..72` left lava pit.

**Strategy comparison on exact V8 `r270` arrival (`0xB32E`, `E303/M19/S9/PB0`, `beq=0x100B` unless noted) — scratch probes vs chosen endpoint:**

| Approach | Mode | Settled `0xB698` | vs V7 (`4,972f`) | Kill `f` / Death `f` / Sweep `f` | Fight `minE` | Exit `E / M / S / PB` | Unchanged `r272..r283` (`+r284` compat) | Delays / Variant notes |
|---|---|---:|---:|---|---:|---|---|---|
| Inherited V7 `sol_fallback_r271.npz` | `override` | FAIL (`4,972f` on V7) | — | — | `0` | — | FAIL | `0/25` on V8 (`idle 0..12`, `trim 1..12`); dies in `0xB32E` |
| Scratch Clean search: `v2_pure_8S_pb5` (8-Super RTA opener + Charged Plasma) | `override` *(scratch)* | `2,994f` | `−1,978f` (`−32.97s`) | `2,160 / 509 / 78` | `183` | `213 / 20 / 4 / 4` | `r283 OK` (`+16,747f`, `PB1`), `r284=True` | Fastest clear (`−101f` vs chosen), but exits `PB=4` (`PB=1` at `r283`); static `1/13` (`d=0`) |
| **Chosen Clean override: `v8_ridley_prechg_6S_pb5.npz`** (pre-charged Plasma + 6S + Charged Plasma) | **`override`** *(audited)* | **`3,095f`** | **`−1,877f` (`−31.28s`)** | **`1,896` (hitless) / `908` / `17`** | **`233`** | **`248 / 19 / 3 / 5`** | **`r283 OK` (`+16,746f`, `S2 PB3`), `r284=True`** | **Exact V7 `PB=5` match (`+1 PB` above V7 at `r283`), `0` fight damage; static `1/13` (`d=0` only), `0/12` trims** |
| Scratch Clean search: `v2_pure_8S_10M` (8S + 10M + Charged Plasma) | `override` *(scratch)* | `3,366f` | `−1,606f` (`−26.77s`) | `2,052 / 1,010 / 12` | `168` | `303 / 17 / 3 / 2` | Stops at `r279` (`PB=2`) | Insufficient PBs for `r279` (`-2 PB` after `r278`'s `-1 PB`) |
| Scratch Clean search: `v2_0S_pb5` (`0` Supers, 20× Charged Plasma) | `override` *(scratch)* | `3,565f` | `−1,407f` (`−23.45s`) | `2,491 / 786 / 22` | `163` | `213 / 20 / 10 / 5` | `r283 OK` (`+16,747f`, `S9 PB3`), `r284=True` | Preserves all `S=10`, `+470f` slower than chosen; static `1/13` (`d=0`) |
| Scratch Clean search: `v2_prechg_7S_3M` (pre-chg + 7S + 3M) | `override` *(scratch)* | `3,734f` | `−1,238f` (`−20.63s`) | `2,409 / 1,024 / 19` | `53` | `58 / 17 / 5 / 5` | `r283 OK` (`+16,747f`, `S3 PB2`) | Lower HP margin & slower than `prechg_6S` |
| Scratch Clean search: `v2_prechg_9S` (pre-chg + 9S opener) | `override` *(scratch)* | `3,736f` | `−1,236f` (`−20.60s`) | `2,409 / 1,024 / 27` | `53` | `58 / 19 / 4 / 5` | `r283 OK` (`+16,746f`, `S2 PB2`) | Exhausting all 9 Supers leaves `S=0` at kill, forcing Super drops |
| Scratch legal beam variant: `v2_spazer_to_6S` (`beq=0x1007` -> Pause equip `0x100B`) | `override` *(scratch)* | `3,770f` (`+279f` pause) | `−1,202f` (`−20.03s`) | `2,654 / 786 / 46` | `168` | `198 / 19 / 4 / 5` | `r283 OK` (`+16,746f`, `S2 PB2`) | Proves legal Pause-menu Plasma equip beats Spazer (`0x1007`) by ~2,500f and V7 by `1,202f` |
| Best pure-reactive zero-restore (`V24 hop_8S_10M`, Pogo-abort P3) | `skill` *(scratch)* | `3,154f` | `−1,818f` (`−30.30s`) | `2,019 / 749 / 94` | `43` | `83 / 17 / 2 / 4` | Stops at `r279` (`S=2 -> S0` after `r278`) | Fast kill, but only `1` Super drop (`S=2 < 3`), `0/1` on V7 & Spazer |
| Best pure-reactive zero-restore joining `r283` (`V21 sj_pre6S_22deg`) | `skill` *(scratch)* | `3,992f` | `−980f` (`−16.33s`) | `2,862 / 800 / 66` | `38` | `83 / 20 / 5 / 4` | `r283 OK` (`+16,747f`, `PB1`) | `6/13` on V8 `0..12f` (odd delays `1,3,5,7,9,11`), `0/1` on V7; `+897f` slower & `−195` minE vs chosen |

**Selection rationale (reactive vs Clean override):**
Across 33 restore-free reactive architectures (`V1..V33`: floor turret, crouch/morph, kinematic rollout, left door ledge, ceiling Yo-Yo, instant 8-dir Wave-Plasma fire, Space-Jump kite, tail-aware bunny-hop, and Missile+Super openers), no pure-reactive controller cleared V7 (`E=278`) or Spazer (`0x1007`), and the best `r283`-joining reactive controller (`V21 sj_pre6S_22deg`) was `897f` (`14.95s`) slower (`3,992f` vs `3,095f`), had razor-thin health (`minE=38` vs `233`), exited `PB=4` (`PB=1` at `r283`) instead of `PB=5` (`PB=3` at `r283`), and passed only `6/13` delays. We therefore bank **`v8_ridley_prechg_6S_pb5.npz`** (`mode: "override"`, matching `v7_fallback_credits`'s pattern for `ridley_r271`) as the best verified Clean fight-plus-exit (`3,095f`, hitless Phase 2, exact `PB=5, S=3`, `r272..r283` unchanged + `r284` live compatible), while shipping the reusable zero-RAM-write ROM helpers (`ensure_plasma_equipped`, `sm_rng_step`, `sim_c538_duration`, `predict_c551_drops`) in `combat/ridley.py` for any future reactive-skill upgrade.

**Scoped integration on `main` (uncommitted):**
- `snes/super_metroid/recordings/speed_benchmarks/v8_plasma_ridley_overrides/v8_ridley_prechg_6S_pb5.npz` (gitignored local override matching V7's `v7_early_supers_overrides/` convention; SHA-256 `42107b9c60e0d303577bd3ed4c2d5f1648db64832dee5dfafdff6fb28de2e1ff`).
- `snes/super_metroid/policies/route_profiles/v8_plasma_ridley_wip.json`: added `ridley_r271` (`0xB32E -> 0xB698`, `mode: "override"`, `follow_rows: 12`) and updated description through `r283`; `v7_fallback_credits.json` untouched.
- `snes/super_metroid/combat/ridley.py`: added `ensure_plasma_equipped`, `sm_rng_step`, `sim_c538_duration`, and `predict_c551_drops` (zero RAM writes, zero restores; existing `play_ridley_fight`/`fight_ridley_action` API untouched).
- `snes/super_metroid/tests/test_ridley_combat.py` and `snes/super_metroid/tests/test_speed_benchmark_and_policy.py`: added unit tests for ROM PRNG/carry/hysteresis/missile-weight drop prediction, legal Pause-equip no-op guard, and V8 `ridley_r271` policy rule (preserving V7's `sol_fallback_r271.npz`).

**Audited power-on chain results (`v8_plasma_ridley_wip` vs V7 from Plasma pickup abs `191,810`):**

| Boundary | V7 abs (row `f`) | V8 abs (row `f`) | Saved at 60 fps | V8 `E / M / S / PB` (Delta vs V7) | Status |
|---|---:|---:|---:|---|---|
| W9 `r270` (`0xB32E` Ridley entry) | `236,166` (`808f`) | `230,897` (`809f`) | `+5,269f` (`+1:27.82`) | `303 / 19/20 / 9/10 / 0/5` (`+25 / −5 / +1 / 0`) | Audited (byte-exact vs `v8_pirates_r270_clean`) |
| **`r271` (`0xB698` Ridley exit)** | `241,138` (`4,972f`) | **`233,992` (`3,095f`)** | **`+7,146f` (`+1:59.10`, `+1,877f` local)** | **`248 / 19/20 / 3/10 / 5/5`** (`PB=5` exact match) | **Power-on replay + ROM audit PASS** |
| **Furthest verified `r283` (`0xACB3` Bubble Mountain entry)** | `257,884` (`16,746f` `r272..r283`) | **`250,738` (`16,746f` `r272..r283`)** | **`+7,146f` (`+1:59.10`, `0f` downstream drift)** | **`136 / 24/25 / 2/10 / 3/5` (`−40 / −6 (−5 max) / −5 / +1`)** | **Power-on replay + ROM audit PASS** |

All 12 unchanged downstream rows `r272..r283` joined without rewriting a single row (`r276` used `saved+idle:5`, `r283` used `tape+idle:2`, all other 10 rows joined with `idle:0`). Items (`0x332D`), equipped/collected beams (`0x100B`/`0x100F`), boss bits (`[4,1,5,1,3,0,1,0]`), room `0xACB3`, position `(472,395)`, and pose `12` match V7 exactly; `PB=3/5` is `+1 PB` ahead of V7 (`PB=2/5`), and live scratch replay of `norfair.bubble_floor_exit` (`r284`) cleared to `0xAEDF`. Both prefix boundaries match bit-for-bit (`v8_pirates_r270_clean` through `230,897f`; `v7_fallback_r283_clean` through `192,175f`, Plasma pickup unchanged at `191,810`).

**Audited endpoint proof (`OUT = /home/v/.hermes/cache/scratch/neon-v8-ridley.44kTpLoo`):**
- `v8_ridley_r283_clean.{json,npz,state}` (`250,738f`, `rooms_cleared=207`, `accepted=true`, `rom_vanilla=true`, `state_loads=0`, `ram_writes=0`, `deaths=0`, `endpoint_matches=true`):
  - `tape_sha256`: `ac3ed772f6150f75d81a605c9a70adcb6477b939c993ff06f8780d2e931377ed`
  - `endpoint_sha256` (build = guarded power-on replay = independent ROM audit `RESULT PASS`): `c38dc12ddf2ad12152be478e8c2c1d6bad9414396a23ca874e0f1298a3dd476f`
- Scratch probes (non-audited exploratory artifacts in `$OUT`): `v8_r270_arrival.state`, `v7_r270_arrival.state`, `v8_spazer_clean_arrival.state`, `ceiling_v2_*_pb5.npz`, `probe_*.py`, `bench_*.py`, `v8_ridley_r283_{build,audit}.log`.

```bash
# Reproducible verification commands (from repo root with headless env:
# PYGLET_HEADLESS=true QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy)
uv run --no-sync pytest tests/test_docs.py \
  snes/super_metroid/tests/test_ridley_combat.py \
  snes/super_metroid/tests/test_speed_benchmark_and_policy.py -q
uv run --no-sync python -m super_metroid.splice policy show v8_plasma_ridley_wip
uv run --no-sync python -m super_metroid.splice policy build v8_plasma_ridley_wip \
  --source-stem snes/super_metroid/recordings/speed_benchmarks/v7_fallback_r283_clean \
  --through-row 283 --max-delay 12 --stem "$OUT/v8_ridley_r283_clean"
uv run --no-sync python snes/super_metroid/scripts/tools/audit_master_tape.py \
  --stem "$OUT/v8_ridley_r283_clean"
```

**Remaining open work / non-blocking caveats:**
- `ridley_r271` is currently a Clean searched `override` (`1/13` static delay tolerance at `d=0`, stored in gitignored `recordings/speed_benchmarks/v8_plasma_ridley_overrides/v8_ridley_prechg_6S_pb5.npz`) rather than a tracked reactive `skill`. If upstream V8 rows (`r224..r270`, e.g. rank-3 `r263–r266` Red Kihunter round trip) are later edited and shift the `0xB32E` arrival RNG/position, `ridley_r271` will either need a fresh Clean override for the new arrival or a reactive `norfair.ridley_clean` upgrade closing the `~900f` / survival gap vs `V21`.
- Rows beyond `r283` (`r284` through credits) were intentionally left out of scope (`r284` Bubble Mountain compatibility was spot-checked live in scratch and passed with `PB=3 -> 2`).

### 2026-11-24 — r271 Ridley autopilot (`norfair.ridley_autopilot`): dispatcher banked, reactive fresh-arrival kill NOT yet reliable

**Status in one line.** The dispatcher, the fingerprint-guarded fast path, the reactive
death-grab/drop sweep, and the lava-safe exit are in `combat/ridley.py` and wired as a
separate profile. Fresh arrivals that miss the fingerprint still **die in the reactive fight**.
Do not switch `v8_plasma_ridley_wip` (the audited override, kept as the speed benchmark) to
the autopilot.

**What is where (uncommitted, dirty-tree safe).**
- `combat/ridley.py`: `play_ridley_autopilot` and `play_ridley_autopilot_reactive` (the fast
  path off). Also `RidleyAutopilot` (phases), `ReactiveFighter`, `choose_plan`, `PLANS`,
  `ResourceTargets`, `enemy_hitboxes` (static ROM decode of the boss's extended-spritemap
  hurt boxes), `ridley_fingerprint` and `FAST_PATH_FINGERPRINT`.
- Skills `norfair.ridley_autopilot` and `norfair.ridley_autopilot_reactive` are in
  `splice/route_policy.py`. Profile `policies/route_profiles/v8_ridley_autopilot_wip.json`
  inherits `v8_plasma_ridley_wip` and overrides only `ridley_r271` (skill).
- Fast-path reference, a new gitignored file next to the untouched tape:
  `recordings/speed_benchmarks/v8_plasma_ridley_overrides/v8_ridley_prechg_6S_pb5.reference.json`.
  It holds the array SHA-256 `4ffe9267…`, a 24-field entry fingerprint, and a per-frame
  `(room, sx, sy, rx, ai)` trace.
- Tests: `test_ridley_combat.py` (plan choice, drop targets, fingerprint schema, ROM
  hitboxes) and `test_speed_benchmark_and_policy.py` (profile/skills). 21 pass.

**Dispatcher (live state only; no RAM writes, restores or forks).**
1. In `0xB698`, settle. With the Ridley bit set in `0xB32E`, go straight to the exit.
2. **Fast path**: replay the audited tape only if all 24 fields match (Samus pos/subpixels/
   pose/facing/velocity, E/M/S/PB, selected, beams, items, charge, RNG, Ridley x/y/ai/hp/timer).
   It compares every frame with the reference and hands off to the reactive phases on the
   first mismatch. Phase-locking for 1..12f entry delays was tested and rejected: Ridley and
   RNG are delay-invariant, but the walk lands at subpixel `169/0` instead of `168/0x8000`, and
   a 6,000-state offline search found no input correction. So the fast path stays exact-arrival only.
3. Legal Pause equip of collected-but-unequipped Plasma. A `no_plasma` event records an arrival without it.
4. **Reactive fight.** `choose_plan` picks one of these. `ammo_rich` takes an opener of
   min(6, S−3) Supers; `charge_only` is used when S−3 < 3. `low_health` (E < 120) uses a wider
   margin and a tail-side 72 px stance. The switch happens mid-fight when E drops below 120.
   - The fighter stays grounded and scores reachable floor x against the hazards. These are the
     ROM hurt boxes, the tail segments (tip half-size 14), the hover "pogo post" at
     rx+side·(22..32), the pogo bottom grab (|dx| < 20) and fireballs, all with linear prediction.
   - It is aware of moonwalk (`$0A1E` flips to the move direction, 0.5 px/f) and turns cheaply
     after a shot.
   - Firing is UP/diag/horizontal from ROM-box ray tests. A lava-pit escape covers knockbacks and grab throws.
5. **Death and drops**: dodge without firing until `0xC538`, step under Ridley for the 0-damage
   death grab, wait through `0xC551..0xC5C8`, then sweep from `0xC5DA` on. The PB target is 5
   (needed ≥4), S 3, and energy only if E < 60, from the V7 r272..r307 audit; Missiles are not
   needed. A sweep budget of 420f runs after the boss bit.
6. **Exit**: Space Jump over the x48..72 pit to the dry ledge, shoot the door, walk through. If
   Samus starts in the pit, step out from under the ledge and jump. Then settle in `0xB698`.
   A settled exit below PB4/S3 logs `resource_deficit` and outcome
   `exit_settled_resource_deficit`, never a plain pass.

**Measured coverage.** The machine-readable matrix is
`/home/v/.hermes/cache/scratch/opus-ridley-autopilot.BopOwvTs/ridley_autopilot_matrix.json`
(built from `matrix_v3.json`; earlier code: `matrix_v1/v2.json`, `quick_v2.json`). The
checkpoint provenance is in `checkpoints_provenance.json` and the states are in `states/`.
"Checkpoint-derived" means cut from the audited tape (offline), not a power-on run.

| Case (provenance) | Path | Exit | Downstream |
|---|---|---|---|
| V8 r270 arrival d0 (natural) | fast path | 3,095f, minE233, E248/M19/S3/PB5 | joins r283 |
| V8 d1..d12, V8 reactive-only, V7 d0/d6, V8 Spazer (pause equip ran), Super/Missile-selected, no-Supers (S0) (natural / legal-input; 19 cases) | fast path rejected → `ammo_rich`/`charge_only` → `low_health` | **dies** in the fight | — |
| late fight, Ridley HP 4,500, E303 (checkpoint-derived) | `charge_only` → `low_health` | 2,784f kill + exit, **minE 3**, E108/S3/**PB0** → `resource_deficit` | r278 fails (needs PB) |
| late fight, HP 2,700 (checkpoint-derived) | `charge_only` | 1,692f, minE233, E258/S7/PB3 → `resource_deficit` (PB<4) | joins r283; r284 would lack its PB |
| HP 900 / post-kill grab / death carry / drops spawning (checkpoint-derived) | `charge_only` death path | 515–1,304f, minE233–288, PB5, S3–5 | all join r283 |
| boss bit already set in room / post-exit handoff in `0xB698` (checkpoint-derived) | `already_cleared` exit / settle | 294f / 0f, PB5 | join r283 |

Totals: 28 cases, 9 settled exits, 8 joins through r283 (1 natural fast path + 7 checkpoint-derived).
The re-entry case could not be built: 400f of RIGHT from the settled `0xB698` did not leave the
tank room, so it tests the settle-only path and not an `0xB32E` re-entry.

**Why fresh arrivals still die (measured, offline branch diagnosis in scratch).**
- Under the jaw, 17/22 pogo runs ended in a direct grab (`0xBBC4` −40, then `0xBC2E` −30). The
  grab fires at the bottom of a bounce for |dx| ≲ 15.
- The pogo drifts toward Samus at ~0.5 px/f from 16..50 px and ~0 at ≥64 px. A grounded
  stance therefore gets pinned at a wall (x < 90 or > 196), where the tail post, grab and swoop all reach.
- With 30f of notice, 29/36 hits were avoidable by some simple macro (mostly spin jumps);
  with 15f, 20/36. An always-on 4f spin escape made things worse, so it ships disabled
  (`spin_escape=False`).
- **Next step:** choose the escape macro with recorded Samus trajectory templates scored
  against predicted hazards ≥30f ahead (pure math, no forks), then add a cross-under move to
  break wall pins.

**Reproduce (repo root, headless env set; scratch `OUT=/home/v/.hermes/cache/scratch/opus-ridley-autopilot.BopOwvTs`).**
```bash
uv run --no-sync pytest snes/super_metroid/tests/test_ridley_combat.py snes/super_metroid/tests/test_speed_benchmark_and_policy.py -q
uv run --no-sync python $OUT/make_fast_reference.py          # reference json (refuses to overwrite)
uv run --no-sync python $OUT/eval_repo.py matrix_v3           # coverage matrix (+r272..r283 joins)
uv run --no-sync python $OUT/consolidate_matrix.py matrix_v3  # -> ridley_autopilot_matrix.json
uv run --no-sync python $OUT/build_autopilot.py v8_autopilot_r283_clean 283                    # policy build, power-on verify
uv run --no-sync python $OUT/build_autopilot.py v8_autopilot_credits_clean all v7_fallback_credits_clean
```
Then the ROM audit:

```bash
uv run --no-sync python snes/super_metroid/scripts/tools/audit_master_tape.py --stem $OUT/v8_autopilot_r283_clean
```

**Power-on proof (full prefix, autopilot profile).** The public builder ran
`v8_ridley_autopilot_wip` through r283 with source `v7_fallback_r283_clean` and
`max_delay 12`. r271 executed `norfair.ridley_autopilot`, which engaged the fast path for
3,095f with E248. The result is `$OUT/v8_autopilot_r283_clean.{json,npz,state}`:
- 250,738f, 207 rooms, `success` true, `state_loads` 0, `ram_writes` 0, `deaths` 0,
  `endpoint_matches` and `all_leaves_match` true;
- tape `ac3ed772…`, endpoint `c38dc12d…`. Both are byte-identical to the audited
  `v8_ridley_r283_clean` override build;
- the independent `audit_master_tape.py` gives **RESULT PASS**: snapshot matches, ends at
  `0xACB3 (472,395)` with E136/M24/S2/PB3.

This proves only the fast-path route, the exact V8 arrival. No reactive kill is in any power-on tape.

**Credits continuation (unproven attempt).** The same profile with source
`v7_fallback_credits_clean` and `through_row all` ran r284 `bubble_floor_exit` (865f) and
r310 (690f), plus unchanged rows to r321. It **stopped at r322**, the Big Boy Room
(`0xDCB1 -> 0xDCFF`) source row: "failed to re-sync after policy change". That was at
279,522f, 238 rooms, artefact `$OUT/v8_autopilot_credits_clean.*`. The builder skips the
power-on proof on a stop, so this tape is not proven. The Ridley exit is identical to the
override's, so this is a downstream V8 timeline join (shared with `v8_plasma_ridley_wip`), not
an autopilot effect. Next action: a scoped r322 rejoin or skill repair from the r321 leave.

### 2026-11-25 — Post-Ridley through G4 (`v8_ridley_to_g4_wip`): 100% reactive `r272..r312`, `−9,117f` (`−2:31.95`) vs audited V8 incumbent

**Status in one line.** Separate profile `policies/route_profiles/v8_ridley_to_g4_wip.json`
(parent `v8_plasma_ridley_wip`, keeping `v7_fallback_credits`, `v8_plasma_ridley_wip`, and
`v8_ridley_autopilot_wip` untouched) replaces **100% of scoped rows `r272..r312`** (Ridley Tank
Room `0xB698` through Golden Four Statues `0xA66A` and settled Tourian First Room `0xDAAE`)
with **34 restore-free, state-triggered reactive skills** (`0` human tape slices, `0` static
overrides, `0` searched buttons in `r272..r312`). Fresh power-on build, guarded replay, and
independent zero-harness vanilla ROM audit all **PASS** at **`262,663f`** (`0` loads, `0` RAM
writes, `0` deaths), saving **`+9,117f` (`+2:31.95`)** vs audited V8 incumbent (`271,780f`) and
**`+16,264f` (`+4:31.07`)** vs audited V7 (`278,927f`).

**True clock & verified endpoints (60 fps, `ceres_control_frame = 8,542`):**

| Boundary | `v8_ridley_to_g4_wip` | V8 Incumbent (`v8_plasma_ridley_wip`) | Saved vs V8 | V7 (`v7_fallback_credits`) | Saved vs V7 |
|---|---:|---:|---:|---:|---:|
| Prefix end `r271` settled `0xB698` | `233,992f` | `233,992f` (byte-identical) | `0f` | `240,938f` | `+6,946f` |
| **Golden Four Statues entry (`0xA66A`, `r311`)** | `259,429f` (`25,437f` scoped) | `268,428f` (`34,436f` scoped) | **`+8,999f` (`+2:29.98`)** | `275,575f` | **`+16,146f` (`+4:29.10`)** |
| **Benchmark `g4` split (1st `0xDAAE` frame)** | `262,494f` abs / **`1:10:32.53` RTA** | `271,612f` abs / `1:13:04.50` RTA | **`+9,118f` (`+2:31.97`)** | `278,759f` abs / `1:15:03.62` RTA | **`+16,265f` (`+4:31.08`)** |
| `Ridley -> G4` split (`ridley` → 1st `0xDAAE`) | **`28,793f` (`07:59.88`)** | `37,911f` (`10:31.85`) | **`+9,118f` (`+2:31.97`)** | `37,988f` (`10:33.13`) | **`+9,195f` (`+2:33.25`)** |
| **Settled Tourian (`0xDAAE`, `r312` leave)** | `262,663f` (`28,671f` scoped) | `271,780f` (`37,788f` scoped) | **`+9,117f` (`+2:31.95`)** | `278,927f` | **`+16,264f` (`+4:31.07`)** |

- **Comparable-clock sub-55 context:** `v8_ridley_to_g4_wip` reaches `g4` at **`1:10:32.53` RTA** vs KPDR reference `g4` **`47:40.78`** (`+22:51.75` gap; full-run sub-55:00 ship budget is `55:00.00` = `198,000f` RTA including Tourian + Escape).
- **Final settled `0xDAAE (128, 65531)` inventory:** `pose=155`, `E=484/499` (`+2 HP` vs incumbent `482/499`), `M=25/25`, `S=9/10`, `PB=5/5`, `items=0x332D`, `beams=0x100B/0x100F`, `event_flags=[193,31,32,0,0,0,0,0]`, `boss_bits=[4,1,5,1,3,0,1,0]` (exact gear/ammo/event/boss parity with incumbent).
- **Prefix vs scoped runtime provenance:**
  - Prefix `r1..r271` (`233,992f`, 210 rows): byte-for-byte identical to both `v8_incumbent_g4_clean.npz` and audited `v8_ridley_r283_clean.npz` (`prefix_actions_sha256 = b092c3cc56c6fb94…`); retains inherited V7/V8 prefix tapes, overrides (`v8_ridley_prechg_6S_pb5.npz`), and skills.
  - Scoped `r272..r312` (`28,671f`, 34 segments): **100% `room-controller` (`34/34` segments, `0` human tape slices, `0` static overrides, `0` searched buttons)** — down from incumbent's 39 rows / `37,788f` (`24` human tape/retimed slices, `13` saved/override static slices, `2` skills).

**Code changes (uncommitted on `main`, every source file `< 1,000` LOC):**
- `routes/controller_common.py` (971 LOC): shared moonwalk-safe steering (`moonwalk_steer`), Space Jump cadence (`space_jump_want_a`), ceiling/wall-pin-guarded `fly_gates`, elevated-sill `beam_door_exit`, `run_corridor_to_door`, `wait_elevator_arrival`, `board_elevator`, `place_power_bomb`, `read_room_tile_type`, `ensure_beam_ready`, `check_alive_and_room`.
- `routes/kpdr/norfair/ridley_return.py` (953 LOC, new): 11 active skills (`r272..r283`) + 1 ranked alt (`play_spring_ball_maze_direct`, `674f`). Major gains: `r272-273` Ridley Tank `+760f` (`733f`, beats `#4010M` `742f`), `r278` Wasteland `+1,313f`, `r279` Red Kihunter `+2,356f`, `r281` Spring Ball Maze (`+5M` kept for MB ammo margin) `+355f`, `r282` Three Musketeers `+668f`.
- `routes/kpdr/norfair/business_frog.py` (524 LOC): 5 active skills (`r284..r290`), led by `play_bubble_direct_to_farm` (`r284..r286`, `936f` vs `1,470f`, `+534f`, skipping Purple Shaft `0xAEDF`).
- `routes/kpdr/red_tower/red_stack.py` (900 LOC): 10 active skills (`r291..r304`), led by `play_red_tower_direct_to_hellway` (`r297..r301`, `1,715f` vs `4,352f`, **`+2,637f` / `+43.95s`**, skipping Skree Boost loop + 0 Supers + rising `r10` ceiling break with zero shaft drop).
- `routes/kpdr/tourian/entry.py` (708 LOC): 8 active skills (`r305..r312`) + 1 ranked alt (`play_landing_site_direct`, `600f`), keeping existing V7 `play_green_pirates_to_statues` untouched. Gains: `r307` Gunship full refill `+334f`, `r308` Parlor `+48f`, `r309` Terminator `+45f`, `r310` Green Pirates `+43f` (exact 1 Super), `r311` Statues Hallway `+33f`, `r312` Statues Room + Tourian elevator `+118f`.
- `splice/route_policy.py` (`SKILL_REGISTRY` extended with all 36 skills), `policies/route_profiles/v8_ridley_to_g4_wip.json` (new), `tests/test_speed_benchmark_and_policy.py` (+2 unit test suites; 31 tests pass).

**Audited proof & checkpoint diagnostics (`OUT = /home/v/.hermes/cache/scratch/neon-v8-ridley-to-g4.W4NIxrAN`):**
- **Power-on proof (`v8_ridley_to_g4_clean.{json,npz,state}`):** `262,663f`, `rooms_cleared=230`, `state_loads=0`, `ram_writes=0`, `deaths=0`, `rom_vanilla=true`, `endpoint_matches=true`, `all_planned_crossings_match=true`, `tape_sha256 = e422d40886eb4f03143b0a6676fb1ba72dcdd2aab87b055379fe6abc6a02752e`, `endpoint_sha256 = 0cf99d0b21b8da9e6abfeb2623612de037393722fd6b4c0cdc2e16b41a3201aa`. Independent `audit_master_tape.py` (`v8_ridley_to_g4_audit.log`): **`RESULT PASS`**, exact snapshot SHA-256 match.
- **Audited V8 incumbent (`v8_incumbent_g4_clean.{json,npz,state}`):** `271,780f`, `endpoint_sha256 = dd2f825658e51a0d2c31d2c9006bbc5b2e81b3a50ec909a277c4948c9f027b1a`, independent ROM audit **`RESULT PASS`**.
- **Machine-readable ledger:** `$OUT/v8_ridley_to_g4_ledger.json` (per-segment timings/provenance, TAS provenance `sniq_any_3653M` & `sniq_100_4010M` under `lsnes rr2-beta25` / `bsnes v085 Compatibility`, ranked alternatives, and next bottlenecks).
- **Checkpoint diagnostics (separate from power-on proof):** `robustness_report.json` passed **310/310** delay sweeps (`0..12f` on all 12 complex skills; `0,2,4,6,8,10,12` on all 22 corridor/shaft/elevator skills), **20/20** arrival variants (wrong weapon, crouch/morph, reverse turn-step), **6/6** incumbent cross-arrivals, and **5/5** zero-frame entry rejections. Live downstream diagnostic from settled `r312`: `r313-315 TourianFirst` PASS (`887f -> 0xDAE1 (1496,139) E=470/499 M=25/25 S=9 PB=5`); out-of-scope existing `r316 metroid_room_1` timed out at `(19,139)` due to RNG variance despite exact gear/ammo/event parity and `+2 HP` vs incumbent.

**Ranked alternatives retained (not promoted due to downstream resource proof requirements):**
1. `norfair.spring_ball_maze_direct` (`r281`, `674f`, `+749f` faster than active `+5M` `1,423f`): leaves `max_M=20` (`MB ammo_eq=41` vs `46`, floor `38`); defer promotion until `r322` Big Boy is fixed and Mother Brain is end-to-end proven with `max_M=20`.
2. `tourian.landing_site_direct` (`r307`, `600f`, `+1,222f` faster than Gunship `1,822f`): skips refill (`E=233, S=3, PB=2`); unviable for current Metroid Rooms 1–4 (`~300+ HP` damage) and Tourian Super budget.
3. Offline TAS vertical-speed-keep / G-mode clips (`sniq_any_3653M`, `sniq_100_4010M` in Wasteland/Red Kihunter/Fireflea/Red Tower, `vy=92..100 px/f`): rejected as non-robust glitches incompatible with restore-free `0..12f` delay-tolerant skills.

**Next ranked bottlenecks:**
1. **`r322` Big Boy Room (out of scope here):** blocks credits power-on proof past G4 and blocks end-to-end evaluation of `r281` direct (`+749f`).
2. **`r283` Single Chamber (`1,362f` vs incumbent `1,078f`, `−284f`):** spending 1 spare PB (2 spare before Gunship) or low-arc bomb pass around `c61`/`c48` can recover `~300–450f`.
3. **`r275` LN Farming (`706f` vs `576f`, `−130f`) & `r302` Hellway (`594f` vs `472f`, `−122f`):** faster grounded runup / intermediate ledge sprint before Space Jump takeoff (`~300–400f`).
4. **`r307` Gunship save-prompt RAM trigger (`1,822f`) + LN momentum polish (`r278`/`r279`/`r282`):** reading exact `$1C1F` prompt state + tighter Speed Booster/mockball lines (`~500–800f`).
5. **Pre-Ridley prefix `r1..r270` & Tourian/Escape:** primary source of the remaining `+22:51.75` gap to KPDR reference G4 (`47:40.78`) and sub-55:00 ship target.

```bash
# Exact rerun commands (from repo root, with headless env:
# QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy PYGLET_HEADLESS=true)
OUT=/home/v/.hermes/cache/scratch/neon-v8-ridley-to-g4.W4NIxrAN
uv run --no-sync pytest \
  snes/super_metroid/tests/test_speed_benchmark_and_policy.py \
  snes/super_metroid/tests/test_ridley_combat.py \
  snes/super_metroid/tests/test_v7_reactive_finish.py -q
uv run --no-sync python -m super_metroid.splice policy build v8_ridley_to_g4_wip \
  --source-stem snes/super_metroid/recordings/speed_benchmarks/v7_fallback_credits_clean \
  --through-row 312 --max-delay 12 --stem "$OUT/v8_ridley_to_g4_clean"
uv run --no-sync python snes/super_metroid/scripts/tools/audit_master_tape.py \
  --stem "$OUT/v8_ridley_to_g4_clean"
uv run --no-sync python "$OUT/build_ledger.py"
```
