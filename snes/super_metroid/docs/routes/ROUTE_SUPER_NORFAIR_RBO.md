# Super Norfair v1.1 — HELL Mode RBO Route

Clean live-skill speedrun route for Kenny Cason's (*Kentroid*'s) **Super Norfair v1.1** ROM hack on the **HELL** heat preset in **Reverse Boss Order** (**Ridley → Draygon → Phantoon → Kraid → Mother Brain → Escape**).

- **ROM patch:** `Super Norfair-v1.1.ips` from [kennycason/super_metroid_editor](https://github.com/kennycason/super_metroid_editor/tree/main/projects/Super%20Norfair)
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
| Gravity Suit | Water movement only; **no heat or lava protection** | Suitless heat management remains active after Phantoon |
| Shinesparks | **0 energy cost** | Free shinesparks across Crateria/Brinstar/Norfair/Maridia/Tourian |
| Beams | **Spazer + Plasma stack** | High DPS for Phantoon, Kraid, and Mother Brain |
| Options | **Moonwalk (`$09E4=1`)** and **Icon Cancel (`$09E6=1`)** ON by default | Parlor and Climb moonfalls run cleanly without menu detour |
| Added PLMs | Energy Recharge Stations in **Blue Brinstar E-Tank (`0x9F64`)** and **Ceres Flat (`0xE06B`)**; extra **Energy Tank** in **Dust Torizo (`0xDC65`)**; custom Baby Metroid encounter in **Big Boy (`0xDCB1`)** | Early Blue Brinstar refill (`99/99 HP` via message box 21 confirmation); extra Tourian E-Tank before Mother Brain; **Baby Metroid can be frozen with Ice Beam for a free Baby Skip — DO NOT kill it** or it will not save Samus at Mother Brain |
| Item message boxes | Fast fanfare (~71f vs vanilla 360f); **requires B press to dismiss** (`wait_sn_message`) | Saves ~4.8s per item pickup; zero heat drain while open |

## Verified Progress (Power-On Clean Tape: Rows 0–15)

Power-on verified stem (`0` RAM writes, `0` state loads, `0` illegal opposing D-pad, `$09EC=7` HELL mode and RBO boss order verified on every row):
- `snes/super_metroid/recordings/speed_benchmarks/super_norfair_rbo_v1/super_norfair_rbo_r015_clean.{npz,json}` (**11,404f / 189.75s**)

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
| 15 | `sn_rbo_climb_return` | `0x96BA -> 0x92FD` | 2,016f | `E=6/99`, `M=9/10` |

## Next Work (Act 1 Finish -> Act 8)

1. **Speed up Climb ascent (R15) + keep high HP out of Pit (R14):** Replace 2,016f `play_climb_to_parlor` with a faster wall-jump/searched Climb ascent (~900–1,100f) and/or enforce `E >= 80` on Pit exit so Samus enters Parlor with `E >= 55/99`.
2. **Landing Site Gunship pit-stop & Bomb Torizo (R16–R24):** Climb Parlor → optional 4s Landing Site Gunship refill (`99/99 HP, 10/10 M`) → Flyway → **Bomb Torizo** (`play_sn_bomb_torizo`, Bombs) → Parlor Alcatraz → **Terminator E-Tank (`199/199`)** → Green Brinstar Main Shaft (`0x9AD9`).
3. **Act 2–3 (Brinstar + Upper Norfair prep):** Reserve Tank, Early Supers, Etecoon E-Tank/Supers, Main Shaft PB, Charge Beam, Alpha/Beta PB (15–20 PB for Crystal Flashes), Spazer, Warehouse E-Tank (skip Kraid), Hi-Jump E-Tank/Boots, Ice Beam, Speed Booster (0-energy shinesparks!), Wave Beam, Norfair Reserve.
4. **Act 4–8 (RBO Bosses):** Ridley (Lower Norfair 20 E/s + Crystal Flashes) → Draygon (Suitless Maridia 15 E/s + Plasma) → Phantoon (Wrecked Ship 12 E/s + Gravity) → Kraid Last (6 E/s, skip empty Varia room) → Tourian (20 E/s, Dust Torizo bonus E-Tank, **freeze Baby Metroid to skip without killing**, Mother Brain, Escape → Gunship Credits).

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
