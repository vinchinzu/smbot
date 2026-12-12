# Draygon row 210 research snapshot (historical — superseded by promoted V7 skills)

> **Superseded (2026-11-23):** This frozen diagnostic snapshot has been superseded by the promoted, restore-free reactive skills `maridia.draygon_clean` (row 210, `4,130f`, `E=85/399`, `M=5`) and `maridia.space_jump_pickup` (row 211, `464f`, `items=0x3325`) in `combat/draygon.py` and `routes/kpdr/maridia/post_draygon.py`. Full TAS/wiki/disassembly research, native `lsnes` oracle traces, ablations, power-on proof (`178,245f`, audit `84c4327c2fea…`), 16/16 delay robustness, and downstream frontier through row 218 (`185,930f`, audit `2ec284948900…`) live in [`RESEARCH_REPORT.md`](RESEARCH_REPORT.md) and [`traces/`](traces/). The original snapshot notes below are preserved verbatim as historical context.

**Historical status: BLOCKED, not promoted.** This is a frozen research snapshot for
V7 row 210 (grapple-less Draygon, `0xDA60 -> 0xD9AA`) and row 211 (Space Jump
pickup). Nothing here is registered in `splice/route_policy.py`, wired into a
route profile, or covered by tests. The scripts are copied verbatim from a
private scratch directory and are **not fixed**: they hard-code that scratch
path (`TMP = ...`) and load private `.state` files that are not committed.
Treat them as reading material and as starting points to port into
`combat/draygon.py`. Do not import them from production code.

- `scripts/dlib.py` — boot from a state, raw-step session, RAM readers.
- `scripts/dskill.py` — intro prototype: drop and Super TR, 3 missiles BR, dodge turret shots, hold charge.
- `scripts/run_intro.py` — runs the intro and saves `intro_end_d0.state` (not committed).
- `scripts/dfight.py` + `scripts/run_fight.py` — fight controller v1, keyed on `$0FA8`.
- `scripts/exp1.py`, `falltest.py`, `swoop2.py`, `goop.py` — dev lookahead probes. These use save/restore, so they are diagnostic only.
- [`TRACES.md`](TRACES.md) — selected, condensed console observations behind the claims below, with the original v1 frame trace alongside them.

## Verified baseline vs diagnostic-only

| Item | Status |
|---|---|
| Row-209 leave: `v7_post_kraid_hj_botwoon_r209_clean.{json,npz}`, 173,651f, `0xDA60 (472,139)`, E=250/399, M=8, S=1, PB=3, rng `0x559C` | **Verified** (power-on replay + audit `4225e5c69c80…`, commit `8af8b2ee`) |
| V5 override `draygon_grappleless_exit_clean.npz` from that leave | Diagnostic: dies at f2199 with Draygon at 5000. Previously reported as failing 0–24f retimes. |
| Everything in this directory | **Diagnostic only.** Restore-based lookahead and private states. No power-on proof, no audit. |

No row-210/211 tape, state or proof exists. The successor rows (212–214, 216
and 218 are live Space Jump skills in V5) were **not** checked from any new leave.

## Observed ROM facts (snes9x, vanilla, from the row-209 leave)

**RAM used:** Draygon slot 0 at `$0F78`: x `$0F7A`, y `$0F7E`, hp `$0F8C`
(6000). The AI function pointer is `$0FA8`. Slots 1–3 (`DE7F`, `DEBF`, `DEFF`)
share the slot-0 position, and their radii do not describe the real hitbox
(spritemap hitboxes). Enemy projectiles: id `$1997+2i`, x `$1A4B+2i`, y `$1A93+2i`.
Turret shot id = `0x8E5E`, goop id = `0x8E50`. Samus projectiles: type `$0C18`,
x `$0B64`, y `$0B78`. Boss bit: `$7E:D82C` bit 0.

**Phase map (`$0FA8`), names inferred from behaviour (unverified vs disassembly):**

| Func | Behaviour |
|---|---|
| `871B` → `878B` | Fixed intro, about 1,474f regardless of input. Turrets fire. |
| `87F4` | Pattern dispatcher |
| `88B1` / `8922` / `8951` | Swoop L→R. Dives from the top-left to bottom y=384 at Samus's x (about 105f), then climbs off the right side (about 105f). |
| `89B3` / `8A00` / `8A50` / `8A90` | Mirror swoop R→L |
| `8B0A` / `8B52` / `8BAE` / `8C33` | Goop from the left. Enters low (y≈353–415) and drifts toward Samus at about 1 px/f spraying `0x8E50`. `8C33` = leaves. |
| `8C8E` / `8CD4` / `8D30` | Goop from the right |
| `8E19` | Dash to grab. Only seen after a goop hit sticks Samus. |
| `8F1E` → `8FD6` ↔ `90D4` | Grab and hold. Tail whip every ~150f for −40. |
| `9154`, `9105`, `9124` | Seen around grab release and death. Not classified. |

**Damage and defence:**
- Draygon is immune to uncharged beam (also stated in sm-json-data). A charged Spazer+Wave+Ice shot does 300. Missiles and Supers do damage, but the per-hit values on the body were not cleanly measured. Shots fired while grabbed do 0.
- Gravity contact: swoop −40, whip −40, turret shot −32.
- Morph in place (DOWN, release, DOWN with a 4–8f gap) under a swoop, or running away from it with B, avoided all contact in the grid. Running toward it, spin jumps and plain jumps took −40.
- A standing horizontal shot (y≈438) passes under the swoop body. A diagonal-up (R) charged release anywhere from t≈40 to 100 of the first swoop hit for 300.
- Grab: alternating LEFT/RIGHT (or UP/DOWN) every frame releases in about 58f after one whip. A, shooting and idling never release.
- Goop: uncharged rapid fire every 2nd frame shoots the goop down. Without a goop hit, Draygon goes to `8C33` and leaves with no dash or grab. Running away still gets grabbed.
- Pseudo screw (full-charge spin jump into the swoop): 0 damage in this setup.

**Turrets (PLMs):** BR `(472,344)` and TR `(472,248)` are live (intact inst
`0xDDC5`). BL `(40,296)` is live (inst `0xDCEA`). TL `(40,184)` is already
broken and its spark animation cycles its inst, so ignore it. Broken right turrets cycle
`0xDDF2/F6/FA/FE`, and a hit flash also changes inst briefly. A broken turret
stops firing. Firing rate per 900f: BR 5, TR 5, BL 1–2.
- TR: one Super fired facing right while dropping off the entry ledge at Samus y 247–252 breaks it at about f77, before the muzzle holds a parked shot.
- BR: 3 Missiles, each fired horizontally at Samus y 340–353 while jumping at x≈411.
- Diagonal missiles from the floor get absorbed by turret shots travelling the reverse line (turrets aim at Samus), and by the shot parked at the muzzle (TR parks at (460,257) for about 200f).
- The prototype intro ends at f1475 with E=218, M=5, S=0, TR and BR broken, beam charged. The BL attempt wasted 3 Missiles, so it was disabled.

## Failed approaches (do not repeat)

1. Retiming or widening the V5 static override (49 timing adjustments in an earlier session). The fight is RNG/position dependent.
2. Firing on the same frame as the turn or aim press. The shot leaves in the old pose, so release only on a matching pose (5/6 for diagonal up).
3. Grab detection by Samus pose 186–191 only. Grab pose 236–240 also occurs. Key it on `$0FA8` ∈ grab funcs.
4. The v1 fight controller: 8 hits (to 3600 HP) by f2598, then death at f4334. The causes:
   - BL turret shots: 7 × −32, often while held or morphed.
   - Goop hits during `goop_pop`, which lead to grabs (−40 each).
   - The charged goop release followed by `goop_pop` was not enough to keep goop off.
   - Only one shot per swoop. Morphing prevents recharging before Draygon leaves.
5. Breaking BL with diagonal floor missiles.

## Next unblocker (future session only)

The immediate gate is survival through repeated body phases: handle the left
turret and deny goop-triggered grabs before optimizing damage. Establish this
in a diagnostic branch of the experiment before porting it to production as
a restore-free skill. Measure from the r209 leave and entry delays 0–40f:
1. Break BL too, or add a turret-shot dodge active in every phase. BL damage killed v1.
2. Goop: start rapid fire as soon as `8B52`/`8CD4` begins, aim at the incoming goop (horizontal and diagonal alternating), and spend the charged shot only if no goop is within about 60px.
3. Swoops: dodge by running away with X held, not by morphing, so a second charged shot lands on the climb. This must be validated.
4. Add `9154` and the other unknown funcs to the classifier, then log every frame where damage is taken.

Gate: kill and boss bit with E ≥ about 60 for the exit. Then use the existing
`play_clean_draygon_leave`-style exit (minus Grapple) to `0xD9AA`, the row-211
pickup, and `policy build v7_early_supers --prefix-stem v7_post_kraid_hj_botwoon_r209_clean
--through-row 218`.

## FUTURE online research plan (not done; all leads UNVERIFIED)

No browsing was done in this session. These are leads to check later, not
facts:

- **Version-matched disassembly (highest value).** Look for the community "Super Metroid disassembly" by P.JBoy (bank `$A5` = Draygon) and the Kejardon/Metroid Construction RAM and enemy docs. Extract:
  - names for the `$0FA8` functions in the table above;
  - swoop target selection, how the goop-vs-swoop pattern RNG uses `$05E5`, and the grab-release counter;
  - the turret PLM hit counts;
  - the spritemap hitbox tables.
  Check that the ROM version matches the vanilla NTSC ROM (SHA-1 `da957f0d…`) by comparing routine addresses with the observed `0x88B1`, `0x8A00` and `0x8F1E`.
- **Speedrun wiki / strategy pages.** Check the "Draygon" page on wiki.supermetroid.run (or its successor) and the KPDR any% route notes. Queries:
  - `"Super Metroid" Draygon grappleless strategy`
  - `Draygon goop dodge any% no grapple`
  - `Draygon turret break missiles super`
  - `Draygon pseudo screw damage`

  Extract positions, shot timing and turret-break counts. Check route compatibility: our inventory is Charge+Spazer+Wave+Ice, Gravity, Speed Booster and Morph/Bombs, with no Grapple, Hi-Jump, Space Jump, Plasma or X-Ray, and 5–8 M, 0–1 S, 3 PB.
- **TASVideos.** Search for Super Metroid any% / "no grapple" / "GT Code" submissions and their Draygon segments, and read the submission notes for manipulation and the Draygon kill. Queries:
  - `tasvideos Super Metroid Draygon`
  - `Super Metroid TAS Draygon shinespark kill`

  TAS input movies do not sync on stable-retro snes9x (see the local `AGENTS.md`), so use them for technique only. Assess whether the technique depends on items we lack or on RNG states we cannot reproduce.
- **sm-json-data (local copy, already read).** Its "Shinespark Kill" (3 sparks, 22-tile in-room runway, Gravity) and "Gravity Draygon" strats are leads for a much faster kill with Speed Booster. Verify the spark damage on the ROM before trusting them.

**Future acceptance criteria (unchanged from the handoff):**
- A deterministic power-on `policy build` through row 211, with the Space Jump bit set in `$09A2`/`$09A4` and the settled `0xD9AA` leave.
- `chain --replay` with `all_planned_crossings_match`, 0 state loads, 0 RAM writes, 0 deaths, and an independent `audit_master_tape.py` PASS.
- The skill runs with 0 restores and passes entry delays 0–40f.
- Report the successor result through row 218 separately as the local result versus the frontier.
- Add targeted unit tests (phase classifier, grab mash, turret-break detection) next to `tests/test_draygon_combat.py`.
