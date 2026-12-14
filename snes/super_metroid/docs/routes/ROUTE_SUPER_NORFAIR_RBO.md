# Super Norfair v1.1 — HELL Mode RBO Route

Clean live-skill speedrun route for Kenny Cason's (*Kentroid*'s) **Super Norfair v1.1** ROM hack on the **HELL** heat preset in **Reverse Boss Order** (**Ridley → Draygon → Phantoon → Kraid → Mother Brain → Escape**).

- **ROM patch:** `Super Norfair-v1.1.ips` (`1,186,425` bytes, sha1 `c06756415f2e898f7f9f3c3deaa16141ec9c091b`) -> 4 MiB ROM `roms/SuperMetroid_SuperNorfair.sfc` (`4,194,304` bytes, sha1 `3bf91061c853398951cf12f5aaaf5f5e9266d57c`) from [kennycason/super_metroid_editor](https://github.com/kennycason/super_metroid_editor/tree/main/projects/Super%20Norfair)
- **Setup script:** [setup_super_norfair_rom.py](../../scripts/setup_super_norfair_rom.py)
- **Route package:** [routes/super_norfair_rbo/](../../routes/super_norfair_rbo/)
- **Route plan:** [super_norfair_rbo_route.json](super_norfair_rbo_route.json)
- **Route profile:** [super_norfair_rbo_v1.json](../../policies/route_profiles/super_norfair_rbo_v1.json)

## Super Norfair v1.1 Mechanics (Verified Against Patched ROM)

| Property | Super Norfair v1.1 (HELL) | Impact on RBO Routing |
|---|---|---|
| Opening | Ceres skipped; New Game starts directly on **Landing Site (`0x91F8`)** | Row 0 boots straight into Landing Site with `E=99/99`, `HEAT: HELL` (`$09EC=7`) |
| Heat preset (`$09EC`) | Option Mode `HEAT: HELL` (`1× RIGHT` from default `HOT`; `$09EC=7`) | Every room drains HP continuously; `runner.py` asserts `$09EC == 7` on every row |
| Region heat rates (HELL) | Crateria/Blue `1.3`, Green `2.48`, Pink `3.65`, Red `4.83`, Kraid `6.0`, Upper Norfair `10.0`, **Lower Norfair `20.0`**, Wrecked Ship `12.0`, Maridia `15.0`, **Tourian `20.0`** E/s | Starting 99 HP burns out in ~76s; early **Blue Brinstar E-Tank (`0x9F64`)** right after First Missiles is required to survive the climb back to Bomb Torizo and Terminator |
| Varia Suit | Removed from `0xA6E2` (empty); moved to Bomb Torizo Room (`0x9804`) during **Escape (event `0x0E`)** | Entire run through Mother Brain is suitless; Kraid's Varia Room is skipped |
| GT Code (updated in v1.1) | `$AA:C91E` jumps to `$AA:FA00` reading an SMEDIT-editable 9-word table at `$AA:FA80` (`PC 0x157A80`): `700E / 300R / 100M / 20S / 20PB`, `items=0xF336`, `beams=0x100F` (**no longer grants Varia Suit `0x0001` or Screw Attack `0x0008`**) | Clean RBO does not use GT Code, and Varia remains unobtainable before Escape even if GT Code were used |
| Gravity Suit | Water movement only; **no heat or lava protection** | Suitless heat management remains active after Phantoon |
| Shinesparks | **0 energy cost** | Free shinesparks across Crateria/Brinstar/Norfair/Maridia/Tourian |
| Beams | **Spazer + Plasma stack** | High DPS for Phantoon, Kraid, and Mother Brain |
| Options | **Moonwalk (`$09E4=1`)** and **Icon Cancel (`$09E6=1`)** ON by default | Parlor and Climb moonfalls run cleanly without menu detour |
| Added PLMs | Energy Recharge Stations in **Blue Brinstar E-Tank (`0x9F64`)** and **Ceres Flat (`0xE06B`)**; extra **Energy Tank** in **Dust Torizo (`0xDC65`)**; custom Baby Metroid encounter in **Big Boy (`0xDCB1`)** | Early Blue Brinstar refill (`99/99 HP` via message box 21 confirmation); extra Tourian E-Tank before Mother Brain; **Baby Metroid can be frozen with Ice Beam for a free Baby Skip — DO NOT kill it** or it will not save Samus at Mother Brain |
| Item message boxes | Fast fanfare (~71f vs vanilla 360f); **requires B press to dismiss** (`wait_sn_message`) | Saves ~4.8s per item pickup; zero heat drain while open |

## Verified Progress (Power-On Clean Tape: Rows 0–46)

Power-on verified stem (`0` RAM writes, `0` state loads, `0` illegal opposing D-pad, `$09EC=7` HELL mode and strict RBO boss order verified on every row):
- `snes/super_metroid/recordings/speed_benchmarks/super_norfair_rbo_v1/super_norfair_rbo_r046_clean.{npz,json}` (**34,235f / 569.65s**, exit `E=77/299`, `M=5/15`, `S=1/5`, `items=0x1104` Morph+Bombs+Hi-Jump, `beams=0x1000` Charge, `0` bosses defeated)

| Row | Rule | Room Transition | Frames | Exit State |
|---:|---|---|---:|---|
| 0 | `sn_rbo_boot_hell` | `0x0000 -> 0x91F8` | 1,121f | `E=99/99`, `HEAT: HELL ($09EC=7)`, Moonwalk ON |
| 1 | `sn_rbo_landing_to_parlor` | `0x91F8 -> 0x92FD` | 480f | `E=92/99` |
| 2 | `sn_rbo_parlor_descent` | `0x92FD -> 0x96BA` | 873f | `E=77/99` (Moonwalk-ON moonfall) |
| 3 | `sn_rbo_climb_descent` | `0x96BA -> 0x975C` | 467f | `E=71/99` (Moonwalk-ON moonfall) |
| 4 | `sn_rbo_pit_to_elevator` | `0x975C -> 0x97B5` | 434f | `E=65/99` |
| 5 | `sn_rbo_elevator_to_morph` | `0x97B5 -> 0x9E9F` | 290f | `E=65/99` |
| 6 | `sn_rbo_morph_pickup` | `0x9E9F -> 0x9F11` | 1,235f | `E=42/99`, **Morph Ball (`0x0004`)** |
| 7 | `sn_rbo_cz_to_first_missile` | `0x9F11 -> 0xA107` | 401f | `E=37/99` |
| 8 | `sn_rbo_first_missile` | `0xA107 -> 0x9F11` | 332f | `E=35/99`, **First Missiles (`5/5`)** |
| 9 | `sn_rbo_cz_to_blue_etank` | `0x9F11 -> 0x9F64` | 610f | `E=26/99`, `M=0/5` (opened top-right red door) |
| 10 | `sn_rbo_blue_etank_and_missile` | `0x9F64 -> 0x9F11` | 992f | `E=91/99`, **`M=5/10`** (Blue Missile + custom Energy Recharge Station) |
| 11 | `sn_rbo_cz_return` | `0x9F11 -> 0x9E9F` | 306f | `E=88/99`, `M=5/10` |
| 12 | `sn_rbo_morph_return` | `0x9E9F -> 0x97B5` | 842f | `E=84/99`, `M=5/10` |
| 13 | `sn_rbo_elevator_to_pit` | `0x97B5 -> 0x975C` | 349f | `E=71/99`, `M=5/10` |
| 14 | `sn_rbo_pit_return` | `0x975C -> 0x96BA` | 656f | `E=51/99`, `M=9/10` (5/5 grey-door clear) |
| 15 | `sn_rbo_climb_return` | `0x96BA -> 0x92FD` | 790f | `E=38/99`, `M=9/10` (`play_climb_return_tas`, `gap=0.0`) |
| 16 | `sn_rbo_parlor_to_landing` | `0x92FD -> 0x91F8` | 864f | `E=24/99`, `M=9/10` |
| 17 | `sn_rbo_landing_gunship_refill` | `0x91F8 -> 0x92FD` | 1,478f | `E=79/99`, `M=10/10` (Gunship refill to `99/99, 10/10`, declined Save) |
| 18 | `sn_rbo_parlor_to_flyway` | `0x92FD -> 0x9879` | 595f | `E=60/99`, `M=10/10` |
| 19 | `sn_rbo_flyway_to_bt` | `0x9879 -> 0x9804` | 471f | `E=55/99`, `M=5/10` |
| 20 | `sn_rbo_bomb_torizo` | `0x9804 -> 0x9879` | 1,899f | `E=98/99`, `M=6/10`, **Bombs (`0x1004`)** |
| 21 | `sn_rbo_flyway_return` | `0x9879 -> 0x92FD` | 390f | `E=94/99`, `M=6/10` |
| 22 | `sn_rbo_parlor_alcatraz` | `0x92FD -> 0x990D` | 828f | `E=80/99`, `M=6/10` |
| 23 | `sn_rbo_terminator_etank` | `0x990D -> 0x99BD` | 701f | `E=197/199`, `M=6/10`, **E-Tank #1 (`199 HP`)** |
| 24 | `sn_rbo_green_pirates` | `0x99BD -> 0x9969` | 708f | `E=146/199`, `M=5/10` |
| 25 | `sn_rbo_lower_mushrooms` | `0x9969 -> 0x9938` | 486f | `E=140/199`, `M=5/10` |
| 26 | `sn_rbo_green_elevator` | `0x9938 -> 0x9AD9` | 358f | `E=139/199`, `M=5/10` |
| 27 | `sn_rbo_main_shaft_to_early_supers` | `0x9AD9 -> 0x9BC8` | 899f | `E=115/199`, `M=0/10` |
| 28 | `sn_rbo_early_supers_pickup` | `0x9BC8 -> 0x9AD9` | 1,033f | `E=91/199`, `M=0/10`, **Early Supers (`5/5 S`)** |
| 29 | `sn_rbo_main_shaft_to_dachora` | `0x9AD9 -> 0x9CB3` | 456f | `E=84/199`, `M=0/10`, `S=4/5` |
| 30 | `sn_rbo_dachora_to_big_pink` | `0x9CB3 -> 0x9D19` | 956f | `E=56/199`, `M=0/10`, `S=4/5` |
| 31 | `sn_rbo_big_pink_charge` | `0x9D19 -> 0x9E52` | 1,405f | `E=14/199`, `M=0/10`, `S=3/5`, **Charge Beam (`0x1000`)** |
| 32 | `sn_rbo_ghz_to_noob_bridge` | `0x9E52 -> 0x9FBA` | 1,050f | `E=10/199`, `M=0/10`, `S=3/5` (Zebbo `+20E` + fast pillar/gate/door) |
| 33 | `sn_rbo_noob_bridge_to_red_tower` | `0x9FBA -> 0xA253` | 3,029f | `E=40/199`, `M=0/10`, `S=4/5` (hitless Cacatac bounce refill to `5/5 S`) |
| 34 | `sn_rbo_red_tower_to_sloaters` | `0xA253 -> 0xA618` | 736f | `E=12/199`, `M=0/10`, `S=3/5` |
| 35 | `sn_rbo_sloaters_refill` | `0xA618 -> 0xA253` | 455f | `E=192/199`, `M=0/10`, `S=3/5` (Sloaters Energy Recharge) |
| 36 | `sn_rbo_red_bottom_to_bat` | `0xA253 -> 0xA3DD` | 239f | `E=190/199`, `M=0/10`, `S=3/5` |
| 37 | `sn_rbo_bat_to_below_spazer` | `0xA3DD -> 0xA408` | 400f | `E=177/199`, `M=0/10`, `S=3/5` |
| 38 | `sn_rbo_below_spazer_to_west` | `0xA408 -> 0xCF54` | 444f | `E=163/199`, `M=0/10`, `S=3/5` |
| 39 | `sn_rbo_west_to_glass` | `0xCF54 -> 0xCEFB` | 230f | `E=152/199`, `M=0/10`, `S=3/5` |
| 40 | `sn_rbo_glass_to_east` | `0xCEFB -> 0xCF80` | 226f | `E=143/199`, `M=0/10`, `S=3/5` |
| 41 | `sn_rbo_east_to_warehouse` | `0xCF80 -> 0xA6A1` | 283f | `E=131/199`, `M=0/10`, `S=3/5` |
| 42 | `sn_rbo_warehouse_to_business` | `0xA6A1 -> 0xA7DE` | 291f | `E=129/199`, `M=0/10`, `S=3/5` |
| 43 | `sn_rbo_business_to_hj_shaft` | `0xA7DE -> 0xAA41` | 1,027f | `E=7/199`, `M=0/10`, `S=1/5` (Sova `#1` `+20E` harvest + red door) |
| 44 | `sn_rbo_hj_shaft_to_hj_room` | `0xAA41 -> 0xA9E5` | 890f | `E=201/299`, `M=0/10`, `S=1/5`, **E-Tank #2 (`299 HP`)** + gray door unlocked |
| 45 | `sn_rbo_hj_room_collect` | `0xA9E5 -> 0xAA41` | 555f | `E=150/299`, `M=0/10`, `S=1/5`, **Hi-Jump Boots (`0x0100`)** |
| 46 | `sn_rbo_hj_shaft_to_business` | `0xAA41 -> 0xA7DE` | 675f | `E=77/299`, **`M=5/15`**, `S=1/5` (Hi-Jump Missile Pack) |

## Next Work (Act 3 Upper Norfair -> Act 8)

1. **Act 3 Upper Norfair (from R46 `0xA7DE`, `E=77/299`, `M=5/15`, `S=1/5`, Hi-Jump Boots):** Climb Business Center (`0xA7DE`) -> **Ice Beam** (`0xA815` green door with our `1` Super -> `0xA890`, or farm Sova `+20E` / climb to Warehouse -> Sloaters refill first if HP needed before Ice Beam / Cathedral -> Bubble Mountain -> **Speed Booster** (0-energy shinesparks!) -> **Wave Beam** -> **Norfair Reserve Tank** -> **Crocomire E-Tank + Power Bombs** or Red Tower Alpha/Beta PB + Spazer).
2. **Act 4–8 (RBO Bosses):** Ridley (Lower Norfair 20 E/s + Crystal Flashes) → Draygon (Suitless Maridia 15 E/s + Plasma) → Phantoon (Wrecked Ship 12 E/s + Gravity) → Kraid Last (6 E/s, skip empty Varia room `0xA6E2`) → Tourian (20 E/s, Dust Torizo bonus E-Tank, **freeze Baby Metroid for free Baby Skip — DO NOT kill it**, Mother Brain, Escape → Gunship Credits).

## Commands

```bash
# 1. Fetch Super Norfair v1.1 IPS and patch roms/SuperMetroid.sfc
uv run python snes/super_metroid/scripts/setup_super_norfair_rom.py
uv run python snes/super_metroid/scripts/setup_super_norfair_rom.py --status

# 2. Chain live skills (banks row leave states + actions under custom_integrations/SuperMetroid-SuperNorfair-Snes/scratch/)
export RETRO_SM_MAX_JOBS=4 QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
uv run python -m super_metroid.routes.super_norfair_rbo.runner chain --start 0 --end 10

# 3. Verify bit-exact power-on replay (zero RAM writes, zero state loads, HELL + RBO boss-order verified)
uv run python -m super_metroid.routes.super_norfair_rbo.runner build --through 10

# 4. Run entry-offset sweep on verified rows
uv run python -m super_metroid.routes.super_norfair_rbo.runner sweep --rows 1 2 9 10

# 5. Tests
QT_QPA_PLATFORM=offscreen uv run pytest snes/super_metroid/routes/super_norfair_rbo/test_super_norfair_rbo.py -m "not rom"
QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy uv run pytest snes/super_metroid/routes/super_norfair_rbo/test_super_norfair_rbo.py -m rom
```

## Macro-Acts (RBO: Ridley → Draygon → Phantoon → Kraid → Mother Brain)

1. **Act 0 (Row 0):** Power-on → Option Mode `HEAT: HELL` (`$09EC=7`) → Landing Site (`0x91F8`).
2. **Act 1 (Rows 1–24):** Crateria & Blue Brinstar HELL opening — Morph Ball, First Missile (5M), **Blue Brinstar E-Tank (`0x9F64`, 199 HP + 10M)**, Bomb Torizo (Bombs), Terminator E-Tank (299 HP) → Green Brinstar Main Shaft (`0x9AD9`).
3. **Act 2:** Brinstar Core & Early Power Bombs — Reserve Tank, Early Supers (5S), Etecoon E-Tank (399 HP) + Etecoon Supers (10S), Main Shaft PB (5PB), Charge Beam, Alpha/Beta PB (15PB), Spazer, Warehouse E-Tank (499 HP; no Kraid).
4. **Act 3:** Upper Norfair Hell Run (`10 E/s`) — Hi-Jump E-Tank (599 HP), Hi-Jump Boots, Ice Beam, Speed Booster, Wave Beam, Norfair Reserve Tank (200R), plus Crystal Flash ammo/E-Tank prep.
5. **Act 4 (Boss #1 — Ridley):** Lower Norfair (`20 E/s`, `120 E/s` lava) — Lava Dive / Single Chamber, Wasteland PB, Metal Pirates, Crystal Flashes, **Ridley**, Ridley E-Tank.
6. **Act 5 (Boss #2 — Draygon):** Suitless Maridia (`15 E/s`) — Botwoon + E-Tank, **Draygon** (Grapple Kill / quick kill), Space Jump, Plasma Beam (stacks with Spazer).
7. **Act 6 (Boss #3 — Phantoon):** Forgotten Highway → Wrecked Ship (`12 E/s`) → **Phantoon**, WS E-Tank, Gravity Suit → Gunship refill.
8. **Act 7 (Boss #4 — Kraid):** Warehouse → Baby Kraid → **Kraid** (skip empty `0xA6E2`) → Statues (`0xA66A`).
9. **Act 8:** Tourian (`20 E/s`) — Metroids 1–4, **Dust Torizo bonus E-Tank (`0xDC65`)**, custom Baby Metroid (`0xDCB1`), **Mother Brain**, Escape → Gunship Credits.
