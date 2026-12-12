# Draygon row 210 — captured console traces (diagnostic only)

Condensed notes and excerpts from the 2026-11-22/23 session. Probes start
from `custom_integrations/SuperMetroid-Snes/scratch/v7_post_kraid_hj_botwoon_r209_clean.state`
(the verified row-209 leave) unless noted. Several probes used save/restore
lookahead, so **none of this is Clean proof**. Frame numbers are relative to
the room entry, or to the intro-end state where stated.

## V5 static override replayed from the row-209 leave (`trace1.py v5`)

```
0 ai=871B  S 468 139 hp 250
241 ai=878B
500  S 140 443 hp 218   (turret hit)
1000 S 196 437 hp 186   (turret hit)
1300 S 269 430 hp 154   (turret hit)
1474 ai=87F4 / 1475 ai=88B1
1585 ai=8922 D 285,384 hp 5700   (charged hit 300)
1600 ai=8951 hp 5400
1695 ai=89B3 / 1696 ai=8A00
1800 ai=8A50 / 1801 ai=8A90   S hp 122
1900 hp 5200  S hp 82
1906 ai=8B0A / 1907 ai=8B52
2138 ai=8BAE  S hp 18
END 2199  Samus hp 0 at (272,349); Draygon 5000
```

## Idle Samus (`trace2.py idle`)

Intro `871B` (f0–240) then `878B` (f241–1473) is a fixed ~1,474f wait.
Turret shots `0x8E5E` hit the idle Samus at f306, 595, 762, 924, 1432 (32 each):
250 → 90 before Draygon appears. Swoop `88B1` (L→R descent) bottoms at
y=384 at Samus x; `8951` ascent; `8A00`/`8A90` mirror R→L. Death f1887.

## Original V5 entry (`maridia_probe_row209_clean.state`, M=28; not the real V5 entry)

```
1475 88B1 / 1585 8922 hp 5700 / 1586 8951
1695 8C8E / 1696 8CD4 D 592,384   (goop from right)
1920 8D30 / 2005 8E19 / 2059 8F1E (grab, Samus pose 186)
2101 8FD6 <-> 90D4 every ~150f, -40 per tail whip; Samus pose 188
END 3103 Samus hp 0, Draygon 5100
```

## Grab escape at f2110 (`exp1.py grab`)

```
idle         release@None dhp=0 samus=51
mash_lr      release@59   dhp=0 samus=91
mash_lr4     release@118  dhp=0 samus=91
mash_ud      release@58   dhp=0 samus=91
mash_a       release@None
beam/missile/super while held: release@None, dhp=0 (ammo wasted)
```

## Intro turret handling (`intro.py`, `falltest.py`, `run_intro.py`)

```
patrol 150-360 + react: 1 hit (32)   stand + no react: dies in intro
Super fired during ledge drop at Samus y 247-252 -> TR broken (~f77)
3 missiles jump-fired at x~411, Samus y 340-353 -> BR broken
BR after 3 missiles: 1 trailing shot then none; after 1 Super: none
Unbroken rates per 900f: BR 5, TR 5, BL 1-2
Missiles at TR from the floor diagonal: absorbed by turret shots on the same line
run_intro (break_bl=False): end f1475 E=218 M=5 S=0, TR+BR broken, BL intact
```

## First swoop from intro end (`swoop2.py intro_end_d0 265 LEFT`)

```
diag-up (R) charged release at t=40..100 -> 300 dmg, but contact -40
release t46 then morph (DOWN, gap 4/6/8) at t0 50..90 -> 300 dealt, 0 taken
release t46 then run RIGHT+B (away)       -> 300 dealt, 0 taken
run LEFT / spin / jump                    -> 300 dealt, -40
standing horizontal shot (y~438) passes under the swoop body: 0 dmg
pseudo screw (full charge spin jump into swoop): 0 dmg, -40
```

## Goop phase from v0 state at f843 (`goop.py v0_at843`)

```
idle               taken=40  8B52 -> 8BAE -> 8E19 -> 8F1E -> 8FD6 (grabbed)
rapid_beam_p4      taken=32  ... 8BAE -> 8C33 (leaves; no grab)
rapid_beam_p2      taken=0   ... 8BAE -> 8C33
rapid_beam_diag_p4 taken=0   ... 8BAE -> 8C33
charge_horiz       dmg 300, taken=40, grabbed
run_right_420/330  grabbed
```

## Fight controller v1 from intro end (`run_fight.py intro_end_d0 7000 v1`)

See [`f_v1.tsv`](f_v1.tsv) for the original, unmodified per-frame trace.

```
DMG 312 (8A00) 5700; 1130 5400; 1289 5100; 1610 4800; 1775 4500;
    1905 4200; 2472 3900; 2598 3600
grab 707 (8F1E) and 2279 (from 8C8E goop-right path), 3360, 3964
new func 9154 seen after grab release (not in GRAB_FUNCS)
HIT 770 -32 (BL turret, while held/morphed), 1413 -32, 2632 -32, 2765 -32,
    3307 -32 (goop_pop), 3687 -32, 4334 -26
DEAD 4334: Samus 0, Draygon 3600, releases counted 2 (counter under-reports)
```
