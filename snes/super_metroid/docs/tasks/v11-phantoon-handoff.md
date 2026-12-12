# V11 handoff: faster to Phantoon (2026-12-01, updated)

Owner brief: keep working pre-Phantoon V11 speedups using TAS as reference,
with skills/tooling to break down *why* the TAS is faster and better reusable
functions around what TAS tapes do instead of copying naively.

**Milestone reached: V11 is now 11.5s faster than Kentroid 59:46 at Phantoon
(`24:36.23` vs `24:47.74`) and within `+3.69s` of 55:00 pace (`24:32.54`),
saving `97.28s` (`5,809f`) over the base run.** Built and traced through row
140 (`v11_r140_hj_fast8_clean`, `--skip-replay`, `review trace` + `review
report`); not yet built to credits, power-on proved, audited, or committed.
Earlier: [Charge and escape handoff](v11-charge-escape-handoff.md),
[V11 handoff](v11-handoff.md).

## Where V11 stands at Phantoon

`recordings/speed_benchmarks/v11_wip/v11_r140_hj_fast8_clean` (97,482f total,
traced with `review trace`, compared with `v11_r140_base_clean` 103,291f):

| Reference | At Phantoon | V11 base | V11 now (`hj_fast8`) | Delta vs ref |
|---|---:|---:|---:|---:|
| Kentroid KPDR 59:46 (same route order, Ice before Phantoon) | 24:47.74 | 26:13.52 | **24:36.23** | **-11.51s (ahead)** |
| 55:00 pace (56:28.88 splits scaled, Ice adjusted) | 24:32.54 | 26:13.52 | **24:36.23** | **+3.69s** |

Key split progress vs baseline (`v11_r140_base_clean`):
- **Hi-Jump Boots** (r84): `14:01.90` (`-60.22s` vs base; segment `01:59.72`, `-2.10s` faster than 56:28.88 ref)
- **Speed Booster** (r96): `15:58.68` (`-102.87s` vs base; segment `01:56.78`, `+0.17s` of 56:28.88 ref)
- **First Power Bomb** (r130): `21:25.58` (`-98.00s` vs base; **`-9.57s` ahead of 55:00 pace**)
- **Phantoon** (r140): `24:36.23` (`-97.28s` vs base; leaves with `E=238/399, M=18/20, S=2/5, PB=5/5, beams=0x1003`)

## What was built (TAS breakdown + reusable primitives + reactive/searched skills)

### 1. TAS breakdown & guide extraction (`tas/breakdown.py`)
- `breakdown_slice` decomposes any TAS room slice into semantic phases (`elevator`,
  `item_box`, `moonfall`, `morph_roll`, `climb`, `descent`, `move`), discrete
  events (`item_box`, `wall_kick`, `moonfall`, `mockball`, `down_shot`, `up_shot`,
  `bomb_lay`, `weapon_switch`), and detected techniques.
- `guide_from_slice` extracts clean distance-sampled `(x, y)` `BeamSpec` guide
  polylines directly from TAS traces (skipping elevator rides and frozen message
  boxes), replacing naive TAS button copying.
- `compare_run_to_tas` diffs any TAS slice against `review/<stem>/telemetry.npz`
  (active vs box vs idle frames and missing techniques).
- CLI: `uv run python -m super_metroid.tas.breakdown <slice_or_group> [--vs STEM] [--guide]`.
- Unit tests: `snes/super_metroid/tests/test_tas_breakdown.py` (5 tests).

### 2. Reusable skill primitives
- `routes/skills/basic_moves.py:dismiss_item_box`: closes **any** item message
  box (Energy Tanks, Missiles, Supers, Power Bombs, Boots, Beams, Suits) on the
  exact first accepted frame (`400f` via `$05B6` game frame counter + `$0A42`
  suit handler) while holding the next movement direction.
- `routes/skills/door.py:open_red_door_missiles`: opens red doors with 5
  Missiles fired on exact projectile cooldown (`$0CCC == 0`) from standoff,
  conserving Supers.
- `routes/skills/morph_bomb.py:bomb_block_and_roll`: lays a single morph bomb,
  watches the level-data word until the block clears, and rolls straight through.

### 3. New reactive/searched skills wired in `v11_mainline.json`
- **Row 84** (`v11_business_hijump_fast_r84` -> `norfair.business_hijump_to_cathedral_fast`,
  in `routes/kpdr/kraid/collect_hijump.py` + `return_hijump.py`): **4,446f vs
  6,883f (`-40.62s`, 0 damage, 0 Supers spent)**:
  - Business Center searched drop + 5-Missile red door (`992f` vs `1,238f`).
  - `AA41` pass 1 (`732f` vs `1,341f`): skips E-Tank (no backtrack), kills Sova
    in mid-air with 1 Missile, morph-rolls under the open `r10` crumble column
    (`c19`/`c21`, fallback `c25` bomb block), hops onto `r09`, and fires 1 beam
    shot at the unlocked right door to set permanent door bit `0x50`
    (`$7E:D8BA & 1`) so pass 2 exits immediately without Power Bombs or waiting
    for the Sova's 900f orbit.
  - `A9E5` Hi-Jump Boots (`884f` vs `1,565f`): 1-pass pillar/orb search +
    `dismiss_item_box` (`400f`) + searched return over the pillar.
  - `AA41` pass 2 (`1,506f` vs `1,835f`): searched Hi-Jump climb + Missile +
    `dismiss_item_box` + `bomb_block_and_roll` (1 bomb at `r5 c13`) + E-Tank +
    `dismiss_item_box` + already-unlocked right door exit.
  - Business Center searched Hi-Jump climb (`368f` vs `943f`, 0 wasted jumps).
- **Row 85** (`v11_cathedral_entrance_fast_r85` -> `norfair.cathedral_entrance_fast`,
  in `routes/kpdr/norfair/rising_tide.py`): **566f vs 1,297f (`-12.18s`, 0
  damage, 5-Missile red door conserving Supers)**.
- **Row 86** (`v11_cathedral_fast_r86` -> `norfair.cathedral_fast`): **685f vs
  922f (`-3.95s`, 0 damage)**: Low% TAS upper-platform guide + tiny searched
  1-Super green-door leg (avoids patrolling enemy eating the Super).
- **Row 94-95** (`v11_bat_cave_to_speed_fast_r94_95` ->
  `norfair.bat_cave_to_speed_fast`, in `routes/kpdr/norfair/speed_return.py`):
  **423f vs 961f (`-8.97s`, +20 HP)**: searched Hi-Jump climb breaking `r17 c9`
  and `r10 c10` while rising.
- **Row 99** (`v10_bat_cave_return_r99` -> `norfair.bat_cave_return_five_supers`):
  guarantees `S=5/5` out of Bat Cave farm for the five downstream Super doors
  (rows 101, 111, 129, 134, 138).
- **Row 102** (`routes/kpdr/wave/double_to_wave.py`): bumped `_DC_GATE`
  `max_frames` to `500` with clean fallback to `dc_open_blue_gate`.

### 4. Already-wired rows 77-80 (`kraid.*_tas`) verified in build
- Row 77 (`356f` vs `822f`, `-7.77s`), Row 78 (`451f` vs `1,656f`, `-20.08s`),
  Row 79 (`379f` vs `1,035f`, `-10.93s`), Row 80 (`514f` vs `562f`, `-0.80s`;
  fell back cleanly to `play_zeela_to_etank_clean`).

## Next, in order

1. **Pass 55:00 pace at Phantoon (only `+3.69s` / `222f` left!)** — top clean
   pre-Phantoon targets (all non-TAS-copy searched/reactive skills):
   - **Warehouse Energy Tank Room (r81, `1,245f` vs TAS `663f`, `+582f`)**:
     replace open-loop bomb + fixed fanfare wait with `dismiss_item_box` +
     searched entry/exit (easily `-400f` / `-6.7s`, putting Phantoon around
     `24:29.5` — ahead of 55:00 pace!).
   - **Wrecked Ship Main Shaft + Basement (r137–138, `1,232f` + `967f`, tape)**:
     searched descent/entry (`~500–800f` available).
   - **Warehouse in (r61–71)**: Baby Kraid eastbound (`1,769f` vs TAS `518f`)
     and Zeela (`1,142f` vs `435f`) — note shifts Kraid RNG (r73).
   - **Speed Booster Hall + Room (r96–97)**: `1,027f + 1,042f` (`dismiss_item_box`
     on Speed Booster pickup + searched entry/exit).
2. **Full build through credits**, checking escape rows 333-338 (re-verify after
   earlier `$09D2` key change in `tas_follow.py`), then power-on replay
   (`--replay --require-credits`) and both ROM audits.
