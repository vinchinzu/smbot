# KPDR gaps: where the 1:05:46 run loses time

**Start with the [274-leg comparison](KPDR_GAPS.csv).** Sort `gap_f` descending to find losses, or `row` ascending to follow the route. Positive means we take longer. Figures are from 2026-12-16/17.

The baseline is the KPDR v11 record `v11_tas_f_clean`, now bank `kpdr_v11_rows`. It runs Ceres to Ship in 236,773f (65:46.22). The PRKD record is 151,226f (42:00.43), with a different boss order and loadout. Sub-hour needs 20,773f.

## How the comparison works

Each bank row is split into room legs. A leg runs from settling in a room to settling in the next. That gives 274 legs, and 207 of them have at least one reference for the same door pair:

- `tas_f`: Sniq's any% TAS ([3653M](https://tasvideos.org/3653M), [route](sniq_any_route.json)). Its order is K→R→D→P, with a different loadout and core. Read it as a ceiling.
- `prkd_f`: our own PRKD record bank `prkd_v11b_rows` for the same pair. This is a newer skill, usually with a different loadout.
- `prkd_wr_f`: the human PRKD world record room time ([`PRKD_WR_ROOMS.csv`](PRKD_WR_ROOMS.csv)).

`best_f` is the smallest of the three. Legs inside a farm, fight or pickup row are compared with references that skip the farm, so the total is not a promise.

The legs sum to 60,760f over the best reference, and 71,963f counting only the losses.

## Where the time goes

| Rows | Stretch | v11 f | v11 time | Gap to best f |
|---|---|---:|---:|---:|
| 2–12 | Ceres | 7,511 | 125 s | 622 |
| 13–72 | Landing Site to Kraid (Morph, Bombs, Early Supers, Charge) | 36,625 | 610 s | 13,645 |
| 73–82 | Kraid, Varia and back to the Warehouse | 8,869 | 148 s | 2,714 |
| 83–134 | Upper Norfair (Hi-Jump, Speed, Wave, Ice) and Alpha Power Bombs | 40,216 | 670 s | 13,162 |
| 137–151 | Wrecked Ship, Phantoon, Gravity | 17,988 | 300 s | 5,969 |
| 152–164 | Red Brinstar to Maridia (Red Tower farm) | 8,190 | 136 s | 4,437 |
| 200–232 | Maridia: Botwoon, Draygon, Space Jump, Plasma | 28,261 | 471 s | 4,222 |
| 235–272 | Lower Norfair to Ridley | 32,644 | 544 s | 5,087 |
| 274–290 | Ridley return to the Warehouse | 13,873 | 231 s | 4,162 |
| 291–312 | Back to Tourian | 14,017 | 234 s | 4,372 |
| 313–332 | Tourian and Mother Brain | 22,602 | 377 s | 244 |
| 333–339 | Escape | 5,977 | 100 s | 2,124 |

The two long stretches before Phantoon hold 26,800f of the gap. Tourian and Mother Brain look even only because few of their legs have a reference. The 2026-11-30 handoff ([v11-handoff.md](../tasks/v11-handoff.md)) puts Big Boy, Mother Brain, the Metroid rooms and the escape about 8,500f behind the TAS there.

## The biggest gaps

In the table:

- "Today" is the row replayed by today's KPDR skill from the record's own entry.
- "PRKD skill" is PRKD's skill for the same room pair, run from the same entry.
- "Adopted" means `kpdr_v12_rows` uses it.

| Row | Leg | v11 f | Best f | Gap f | Why it is slow | Status |
|---:|---|---:|---:|---:|---|---|
| 140 | Phantoon → Basement | 5,953 | 2,215 | 3,738 | Lookahead fight on Charge, Wave, Ice and Spazer | Today 3,458 (−2,495) |
| 84 | Business Center ↔ Hi-Jump (5 legs) | 6,883 | 2,481 | 4,402 | Hi-Jump, E-Tank and Missile detour that PRKD does not take here | Route choice, open |
| 156 | Red Tower → Skree Boost | 3,485 | 498 | 2,987 | Geega farm for Power Bombs and energy | Today 1,876. PRKD skill 916 skips the farm, leaving 2 PB, 4 S, 10 M and 177 energy short: rejected |
| 41 | Big Pink → Green Hill Zone | 4,039 | 1,365 | 2,674 | Charge Beam pickup | PRKD skill 2,024, also takes the Big Pink Missile tank: adopted |
| 205 | Botwoon | 3,326 | 1,025 | 2,301 | Kept 8 Missiles and 3 Supers for Draygon | Today 1,693 (−1,633) |
| 99 | Bat Cave → Bubble Mountain | 2,524 | 346 | 2,178 | Gamet farm for the economy after it | PRKD skill cannot reach its farm floor: open |
| 32 | Bomb Torizo | 2,854 | 722 | 2,132 | Fight on natural drops | Today 2,199 (−655). TAS is 722 |
| 322 | Big Boy → Seaweed | 3,191 | 1,446 | 1,745 | Energy drain, then a recharge trip for Mother Brain | PRKD `play_big_boy_skip` (1,682) not tried; needs the MB energy budget |
| 39 | Early Supers → Main Shaft | 2,510 | 902 | 1,608 | Stored buttons (4,093f for the row) | PRKD R34–36 skills: 2,380f for the row (−1,713), but 1 Super and 2 Missiles short and a different Missile tank: open |
| 307 | Landing Site → Parlor | 1,883 | 434 | 1,449 | Gunship refill (full energy and Power Bombs for Tourian) | Today 1,620. PRKD skill 727 skips the refill: rejected |
| 71, 78 | Baby Kraid, both ways | 1,671, 1,742 | 376, 437 | 1,295, 1,305 | Charge-only clears | PRKD R78 skill 535 but 5 Missiles short: rejected. Its R71 skill falls back to the same clear |
| 114 | Ice Beam Snake → Ice Beam | 1,508 | 342 | 1,166 | No Spazer | Open |
| 279 | Red Kihunter Shaft return | 1,820 | 695 | 1,125 | Reactive return | PRKD skill 1,187: adopted |
| 297 | Red Tower climb to Hellway | 1,716 | 638 | 1,078 | Space Jump climb | Today 1,518 |
| 336 | Escape room 4 → Climb | 2,050 | 1,028 | 1,022 | Searched route | Open |
| 281 | Spring Ball Maze return | 1,423 | 412 | 1,011 | +5 Missile pickup for the Mother Brain margin | PRKD skill 398 skips it: rejected |
| 107 | Bubble Mountain → Farm | 1,556 | 575 | 981 | 15f wait for the enemy phase | PRKD skill fails at the PB floor: open |
| 263, 266, 278 | Red Kihunter and Wasteland | 1,861, 1,926, 1,615 | ~700–1,000 | ~900 each | Power Bomb floors and hatches | 263: PRKD skill 1 PB short, rejected. 266: today 1,749. 278: PRKD 1,204, adopted |
| 85 | Cathedral Entrance | 1,301 | 439 | 862 | Saves Supers by spending 5 Missiles | PRKD skill 500: adopted |
| 201 | Mt. Everest → Crab Shaft | 1,239 | 451 | 788 | Short sparks | PRKD skill fails from KPDR: open |
| 164 | Maridia Tube → Main Street | 1,060 | 329 | 731 | Breaks the tube in this row | Today's skill fails (stays in the Tube). PRKD breaks it in an earlier room: open, and it blocks the chain |

## What today's skills do to the record

**Same entries.** Every one of the 198 skill rows was replayed from the record's own entry with today's code:

- 117 reproduce their buttons exactly.
- 75 changed by −11,599f in total. Rows 140, 205, 156, 271, 32 and 221 account for most of it.
- 6 fail: 88, 102, 133, 164, 267 and 331.

**PRKD skills on KPDR rooms.** PRKD's skill was run for each of the 104 KPDR rows that are one room PRKD also crosses:

- 60 beat the best KPDR skill by 10f or more.
- 6 of those were rejected for ammo, energy or a skipped pickup: rows 73, 78, 156, 263, 281 and 307.
- The other 54 leave with the same items, beams and maxima (Big Pink adds one Missile tank), no less ammo, and energy within 40. Together they save about 15,000f from the record's entries.

**Stored-button rows.** The record has 26 rows without a skill, 27,411f in all.

- 2–3, 10–12, 18, 20–22, 25, 35, 39–41, 121–126, 137–138, 161 and 163 replay the stored buttons.
- 333 and 334 replay the stored buttons too, although the record's build played them with a room controller.

Rows 10–12, 18, 20–22, 25, 35, 40–41, 121, 122, 137, 138, 161 and 163 now have PRKD skills in v12. That leaves 2–3, 39 and 123–126 with stored buttons, and 333–334 on room controllers.

## v12 status (2026-12-17, unfinished)

`kpdr_v12_rows` is the record with the 54 swaps and these fixes:

| Row | Fix |
|---:|---|
| 20 | PRKD skill in place of stored buttons, which stopped lining up after the faster Morph pickup |
| 36 | PRKD R31–R33 skills played in order (a rule target may be a list). The KPDR descent timed out after the PRKD Terminator arrival |
| 88 | PRKD skill. The searched wall-kick climb no longer finds its second leg |
| 94 | PRKD skill. The KPDR skill missed the Speed Hall door |
| 121, 122, 163 | PRKD skills in place of stored buttons |

The chain is written through R035 at **−2,397f** against the record. R036 was checked alone at −253f. Rows from R036 on still hold an older partial run, so **do not assemble v12 until the chain reaches R339**. Rows expected to need a fix: 102, 133, 164 and 331. Plan: [plan.md](../plan.md), "KPDR on the bank tools".
