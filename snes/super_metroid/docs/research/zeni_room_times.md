# #54_zeni and #92_zeni: ShinyZeni Any% room times

Two Any% runs by ShinyZeni, read room by room off the stream overlay. Use them as a **comparison layer**:
a room where one run is clearly faster than our best, or where the two differ a lot, is a candidate for a
search or a TAS-follow probe (`plan.md`). Rooms that swing between the runs are the variable ones.

| tag | run | source |
|---|---|---|
| **#54_zeni** | 40:37 Any% "My BEST Any% Speedrun EVER (except Ridley)", Sub-41 #54, 2026-05-21 | <https://www.youtube.com/watch?v=GigbkkRLxFM> |
| **#92_zeni** | 40:55 Any% (GAME & TIMER Sub-41 #92), 2026-12-06 stream | <https://www.youtube.com/watch?v=OKYuKcyGN_8> |

Both are Any% (not Clean) and take the same 202-room route, so the rows line up one to one.

## Files

- [`zeni_room_times_combined.csv`](zeni_room_times_combined.csv): `seq, room, s54, f54, s92, f92, delta_f(92-54), best_s`
  (the table below).
- [`54_zeni_room_times.csv`](54_zeni_room_times.csv), [`92_zeni_room_times.csv`](92_zeni_room_times.csv):
  per-run rows with `video_ts` (position in the VOD) and notes.
- Pipeline (deleted 2026-12-16; restore `scripts/tools/zeni_ocr/` from git history): (`ocr1.sh`/`parse2.py`/`final.py` for #54, `ocr92.sh`/`dedupe92.py`/`parse92.py`/`final92.py` for #92 (its overlay has no `Room Times:` label, so a different crop), `combine.py` aligns them).

## What the numbers are

- The overlay's bottom row, `<room> | RTA | IGT | Lag`, shows the room just left. #54 has a `Room Times:`
  label, #92 does not. `s` is the "(x.xx sec)" value, `f` is `round(s * 60)`, so a frame count can be off by
  one (the overlay truncates to hundredths).
- RTA appears to exclude door transitions (video time between rows exceeds the RTA by about 3.3 s per door), so
  the rows do not add up to the run time. Sum of RTA: #54 1812 s, #92 1830 s. Sum of the
  faster value in every row: 1782 s (an upper bound on a best-of-both stitch, not a real run).
- Ridley, Phantoon, Draygon, Mother Brain and Statues Room are fight/wait rooms; their swing is mostly boss RNG.
- Extraction was OCR (tesseract) with majority/dedupe, so treat a value as +/-0.02 s and spot-check a row
  against the video before acting on it. Known repairs: #54 row 76 (`.86` read, frames say 6.85), #54 Botwoon
  Hallway (overlay glitch, RTA 1095 s, used IGT 5:19f = 5.32 s), #92 `Construction Zone` 2.88 s (the overlay
  names that room `Unknown`).
- Suspect rows, where two neighbours show the same value (an overlay lag or OCR repeat is possible):
  #54 Botwoon Hallway / Aqueduct 4.44 s; #92 Parlor / Terminator Room 3.23 s.
- Not extracted: IGT, lag, splits, pace panel.

## Room times

`Δf` is #92 minus #54 in frames (negative: #92 faster). `*` marks the faster run.

| # | room | #54 f | #54 s | #92 f | #92 s | Δf |
|--:|---|--:|--:|--:|--:|--:|
| 1 | Ceres Elevator Room | 301 | 5.01 | 287* | 4.79 | -14 |
| 2 | Falling Tile Room | 139 | 2.31 | 137* | 2.28 | -2 |
| 3 | Magnet Stairs Room | 205* | 3.41 | 209 | 3.48 | 4 |
| 4 | Dead Scientist Room | 118 | 1.96 | 118 | 1.96 | 0 |
| 5 | 58 Escape | 108* | 1.8 | 111 | 1.85 | 3 |
| 6 | Ceres Ridley Room | 1610 | 26.84 | 1609* | 26.82 | -1 |
| 7 | 58 Escape | 106 | 1.76 | 105* | 1.75 | -1 |
| 8 | Dead Scientist Room | 117 | 1.95 | 116* | 1.93 | -1 |
| 9 | Magnet Stairs Room | 208* | 3.46 | 265 | 4.41 | 57 |
| 10 | Falling Tile Room | 138* | 2.3 | 160 | 2.66 | 22 |
| 11 | Ceres Elevator Room | 274* | 4.56 | 292 | 4.86 | 18 |
| 12 | Landing Site | 914* | 15.24 | 916 | 15.27 | 2 |
| 13 | Parlor | 478 | 7.97 | 474* | 7.9 | -4 |
| 14 | Climb | 229* | 3.81 | 233 | 3.89 | 4 |
| 15 | Pit Room | 263* | 4.38 | 299 | 4.98 | 36 |
| 16 | Elevator To Morph Ball | 78 | 1.3 | 78 | 1.3 | 0 |
| 17 | Morph Ball Room | 1297* | 21.61 | 1302 | 21.7 | 5 |
| 18 | Construction Zone | 170* | 2.83 | 173 | 2.88 | 3 |
| 19 | First Missile Room | 486 | 8.1 | 483* | 8.05 | -3 |
| 20 | Construction Zone | 169 | 2.81 | 167* | 2.78 | -2 |
| 21 | Morph Ball Room | 607* | 10.12 | 611 | 10.18 | 4 |
| 22 | Elevator To Morph Ball | 151 | 2.51 | 151 | 2.51 | 0 |
| 23 | Pit Room | 266* | 4.43 | 272 | 4.53 | 6 |
| 24 | Climb | 735 | 12.25 | 722* | 12.03 | -13 |
| 25 | Parlor | 630 | 10.5 | 628* | 10.47 | -2 |
| 26 | Flyway | 200 | 3.33 | 197* | 3.28 | -3 |
| 27 | Bomb Torizo Room | 1901* | 31.68 | 1902 | 31.7 | 1 |
| 28 | Flyway | 176* | 2.93 | 177 | 2.95 | 1 |
| 29 | Parlor | 471* | 7.85 | 477 | 7.95 | 6 |
| 30 | Terminator Room | 727* | 12.11 | 728 | 12.13 | 1 |
| 31 | Green Pirates Shaft | 431 | 7.19 | 427* | 7.12 | -4 |
| 32 | Lower Mushrooms | 251 | 4.18 | 251 | 4.18 | 0 |
| 33 | Green Brinstar Elevator Room | 77 | 1.28 | 76* | 1.26 | -1 |
| 34 | Green Brinstar Main Shaft | 676* | 11.26 | 678 | 11.3 | 2 |
| 35 | Early Supers Room | 908 | 15.13 | 908 | 15.14 | 0 |
| 36 | Green Brinstar Main Shaft | 179 | 2.98 | 177* | 2.95 | -2 |
| 37 | Dachora Room | 707* | 11.78 | 708 | 11.8 | 1 |
| 38 | Big Pink | 1783 | 29.72 | 1783 | 29.72 | 0 |
| 39 | Green Hill Zone | 618 | 10.3 | 615* | 10.25 | -3 |
| 40 | Noob Bridge | 380* | 6.33 | 383 | 6.39 | 3 |
| 41 | Red Tower | 471* | 7.85 | 509 | 8.49 | 38 |
| 42 | Hellway | 172* | 2.86 | 202 | 3.36 | 30 |
| 43 | Caterpillar Room | 230 | 3.84 | 180* | 3.0 | -50 |
| 44 | Alpha PB Room | 642 | 10.7 | 640* | 10.67 | -2 |
| 45 | Caterpillar Room | 985* | 16.42 | 988 | 16.46 | 3 |
| 46 | Red Brinstar Elevator Room | 245 | 4.08 | 239* | 3.99 | -6 |
| 47 | Crateria Kihunter Room | 440 | 7.34 | 437* | 7.29 | -3 |
| 48 | The Moat | 571* | 9.52 | 573 | 9.55 | 2 |
| 49 | West Ocean | 576* | 9.6 | 580 | 9.67 | 4 |
| 50 | Wrecked Ship Entrance | 181 | 3.01 | 180* | 3.0 | -1 |
| 51 | Wrecked Ship Main Shaft | 676 | 11.26 | 676 | 11.26 | 0 |
| 52 | Basement | 349* | 5.81 | 350 | 5.84 | 1 |
| 53 | Phantoon Room | 2630* | 43.83 | 3358 | 55.97 | 728 |
| 54 | Basement | 304 | 5.06 | 304 | 5.06 | 0 |
| 55 | Wrecked Ship Main Shaft | 260* | 4.33 | 290 | 4.83 | 30 |
| 56 | Wrecked Ship West Super Room | 522 | 8.7 | 519* | 8.65 | -3 |
| 57 | Wrecked Ship Main Shaft | 786 | 13.1 | 780* | 13.0 | -6 |
| 58 | Attic | 556 | 9.27 | 555* | 9.25 | -1 |
| 59 | West Ocean | 720 | 12.0 | 712* | 11.86 | -8 |
| 60 | Bowling Alley Path | 170 | 2.83 | 156* | 2.6 | -14 |
| 61 | West Ocean Between Bowling | 42 | 0.7 | 42 | 0.7 | 0 |
| 62 | Bowling Alley | 2336 | 38.94 | 2336 | 38.94 | 0 |
| 63 | Gravity Suit Room | 637 | 10.62 | 637 | 10.62 | 0 |
| 64 | West Ocean | 406* | 6.76 | 412 | 6.87 | 6 |
| 65 | The Moat | 212 | 3.54 | 162* | 2.7 | -50 |
| 66 | Crateria Kihunter Room | 334 | 5.56 | 325* | 5.42 | -9 |
| 67 | Red Brinstar Elevator Room | 84* | 1.4 | 93 | 1.55 | 9 |
| 68 | Caterpillar Room | 777 | 12.95 | 722* | 12.03 | -55 |
| 69 | Hellway | 176* | 2.93 | 179 | 2.98 | 3 |
| 70 | Red Tower | 601* | 10.02 | 604 | 10.07 | 3 |
| 71 | Bat Room | 146* | 2.43 | 155 | 2.58 | 9 |
| 72 | Below Spazer | 350* | 5.84 | 352 | 5.86 | 2 |
| 73 | Spazer Room | 522 | 8.7 | 520* | 8.67 | -2 |
| 74 | Below Spazer | 411 | 6.85 | 388* | 6.46 | -23 |
| 75 | West Tunnel | 49 | 0.82 | 46* | 0.77 | -3 |
| 76 | Glass Tunnel | 242 | 4.03 | 239* | 3.99 | -3 |
| 77 | East Tunnel | 41 | 0.68 | 41 | 0.68 | 0 |
| 78 | Warehouse Entrance | 77 | 1.28 | 77 | 1.28 | 0 |
| 79 | Business Center | 695 | 11.58 | 695 | 11.58 | 0 |
| 80 | Hi Jump E-Tank Room | 682* | 11.36 | 699 | 11.65 | 17 |
| 81 | Hi Jump Boots room | 585 | 9.75 | 579* | 9.65 | -6 |
| 82 | Hi Jump E-Tank Room | 284* | 4.73 | 319 | 5.31 | 35 |
| 83 | Business Center | 208 | 3.46 | 203* | 3.38 | -5 |
| 84 | Ice Beam Gate Room | 217 | 3.61 | 215* | 3.59 | -2 |
| 85 | Ice Beam Acid Room | 176* | 2.93 | 178 | 2.96 | 2 |
| 86 | Ice Beam Snake Room | 202* | 3.36 | 313 | 5.22 | 111 |
| 87 | Ice Beam Room | 496 | 8.27 | 490* | 8.17 | -6 |
| 88 | Ice Beam Snake Room | 233 | 3.88 | 232* | 3.86 | -1 |
| 89 | Ice Beam Acid Room | 156 | 2.6 | 153* | 2.55 | -3 |
| 90 | Ice Beam Gate Room | 212 | 3.54 | 208* | 3.46 | -4 |
| 91 | Business Center | 61 | 1.01 | 60* | 1.0 | -1 |
| 92 | Cathedral Entrance | 292* | 4.86 | 293 | 4.88 | 1 |
| 93 | Cathedral | 328 | 5.46 | 326* | 5.44 | -2 |
| 94 | Rising Tide | 441 | 7.35 | 437* | 7.29 | -4 |
| 95 | Bubble Mountain | 465 | 7.75 | 272* | 4.53 | -193 |
| 96 | Bat Cave | 184* | 3.06 | 193 | 3.21 | 9 |
| 97 | Speed Booster Hall | 570* | 9.5 | 589 | 9.82 | 19 |
| 98 | Speed Booster Room | 513* | 8.55 | 516 | 8.6 | 3 |
| 99 | Speed Booster Hall | 337 | 5.61 | 337 | 5.61 | 0 |
| 100 | Bat Cave | 283 | 4.71 | 281* | 4.68 | -2 |
| 101 | Bubble Mountain | 114 | 1.9 | 114 | 1.9 | 0 |
| 102 | Single Chamber | 179 | 2.98 | 174* | 2.9 | -5 |
| 103 | Double Chamber | 759* | 12.65 | 764 | 12.73 | 5 |
| 104 | Wave Beam Room | 508 | 8.47 | 507* | 8.45 | -1 |
| 105 | Double Chamber | 268* | 4.46 | 272 | 4.54 | 4 |
| 106 | Single Chamber | 155 | 2.58 | 155 | 2.58 | 0 |
| 107 | Spiky Platforms Tunnel | 549 | 9.15 | 521* | 8.69 | -28 |
| 108 | Volcano Room | 450* | 7.5 | 463 | 7.72 | 13 |
| 109 | Kronic Boost Room | 290* | 4.84 | 293 | 4.89 | 3 |
| 110 | Lava Dive Room | 410 | 6.84 | 407* | 6.79 | -3 |
| 111 | Lower Norfair Elevator | 81* | 1.35 | 83 | 1.38 | 2 |
| 112 | Main Hall | 710* | 11.83 | 711 | 11.85 | 1 |
| 113 | Fast Pillars Setup Room | 368 | 6.14 | 367* | 6.12 | -1 |
| 114 | Pillar Room | 217 | 3.61 | 215* | 3.59 | -2 |
| 115 | Worst Room In The Game | 658 | 10.97 | 647* | 10.78 | -11 |
| 116 | Amphitheatre | 733 | 12.21 | 725* | 12.08 | -8 |
| 117 | Red Kihunter Shaft | 962 | 16.04 | 958* | 15.96 | -4 |
| 118 | Wasteland | 869* | 14.49 | 1030 | 17.17 | 161 |
| 119 | Metal Pirates Room | 738 | 12.3 | 738 | 12.3 | 0 |
| 120 | Plowerhouse Room | 209 | 3.48 | 209 | 3.48 | 0 |
| 121 | Lower Norfair Farming Room | 446* | 7.44 | 577 | 9.62 | 131 |
| 122 | Ridley Room | 5099 | 84.99 | 4628* | 77.14 | -471 |
| 123 | Lower Norfair Farming Room | 409 | 6.82 | 409 | 6.82 | 0 |
| 124 | Plowerhouse Room | 203 | 3.38 | 197* | 3.29 | -6 |
| 125 | Metal Pirates Room | 136* | 2.26 | 138 | 2.3 | 2 |
| 126 | Wasteland | 728* | 12.13 | 759 | 12.65 | 31 |
| 127 | Red Kihunter Shaft | 947 | 15.79 | 907* | 15.11 | -40 |
| 128 | Lower Norfair Fireflea Room | 394* | 6.56 | 403 | 6.71 | 9 |
| 129 | Lower Norfair Spring Ball Maze | 174* | 2.9 | 187 | 3.11 | 13 |
| 130 | Three Musketeers Room | 558* | 9.3 | 681 | 11.35 | 123 |
| 131 | Single Chamber | 765 | 12.75 | 749* | 12.48 | -16 |
| 132 | Bubble Mountain | 429 | 7.15 | 409* | 6.82 | -20 |
| 133 | Upper Norfair Farming Room | 101 | 1.68 | 99* | 1.65 | -2 |
| 134 | Frog Speedway | 217* | 3.61 | 218 | 3.64 | 1 |
| 135 | Frog Savestation | 46 | 0.77 | 44* | 0.73 | -2 |
| 136 | Business Center | 706 | 11.76 | 699* | 11.65 | -7 |
| 137 | Warehouse Entrance | 349* | 5.82 | 432 | 7.2 | 83 |
| 138 | Warehouse Zeela Room | 305 | 5.09 | 293* | 4.88 | -12 |
| 139 | Warehouse Kihunter Room | 208 | 3.46 | 208 | 3.46 | 0 |
| 140 | Baby Kraid Room | 213* | 3.55 | 214 | 3.56 | 1 |
| 141 | Kraid Eye Door Room | 175 | 2.91 | 173* | 2.88 | -2 |
| 142 | Kraid Room | 1288 | 21.46 | 1242* | 20.7 | -46 |
| 143 | Varia Suit Room | 656* | 10.93 | 657 | 10.95 | 1 |
| 144 | Kraid Room | 125 | 2.08 | 125 | 2.08 | 0 |
| 145 | Kraid Eye Door Room | 135* | 2.25 | 138 | 2.3 | 3 |
| 146 | Baby Kraid Room | 250* | 4.16 | 269 | 4.49 | 19 |
| 147 | Warehouse Kihunter Room | 403 | 6.72 | 218* | 3.64 | -185 |
| 148 | Warehouse Zeela Room | 323 | 5.39 | 280* | 4.66 | -43 |
| 149 | Warehouse Entrance | 173* | 2.88 | 178 | 2.96 | 5 |
| 150 | East Tunnel | 43 | 0.72 | 42* | 0.7 | -1 |
| 151 | Glass Tunnel | 90* | 1.5 | 91 | 1.51 | 1 |
| 152 | Main Street | 167* | 2.78 | 168 | 2.8 | 1 |
| 153 | Fish Tank | 135* | 2.25 | 137 | 2.28 | 2 |
| 154 | Mt Everest | 286 | 4.76 | 286 | 4.76 | 0 |
| 155 | Crab Shaft | 182* | 3.03 | 184 | 3.06 | 2 |
| 156 | Aqueduct | 418 | 6.96 | 418 | 6.97 | 0 |
| 157 | Botwoon Hallway | 319 | 5.32 | 311* | 5.19 | -8 |
| 158 | Botwoon Room | 800* | 13.34 | 818 | 13.64 | 18 |
| 159 | Botwoon E-Tank Room | 973 | 16.22 | 949* | 15.81 | -24 |
| 160 | Halfie Climb Room | 164 | 2.73 | 164 | 2.73 | 0 |
| 161 | Colosseum | 383 | 6.39 | 352* | 5.86 | -31 |
| 162 | Pre Draygon Room | 224 | 3.73 | 221* | 3.69 | -3 |
| 163 | Draygon Room | 2851* | 47.52 | 2924 | 48.74 | 73 |
| 164 | Pre Draygon Room | 138* | 2.3 | 160 | 2.66 | 22 |
| 165 | Colosseum | 335 | 5.59 | 334* | 5.57 | -1 |
| 166 | Halfie Climb Room | 161* | 2.68 | 163 | 2.71 | 2 |
| 167 | Botwoon E-Tank Room | 199* | 3.31 | 203 | 3.39 | 4 |
| 168 | Botwoon Room | 83* | 1.38 | 121 | 2.01 | 38 |
| 169 | Botwoon Hallway | 266* | 4.44 | 271 | 4.51 | 5 |
| 170 | Aqueduct | 266 | 4.44 | 223* | 3.71 | -43 |
| 171 | Crab Shaft | 175 | 2.91 | 173* | 2.88 | -2 |
| 172 | Mt Everest | 301* | 5.01 | 307 | 5.11 | 6 |
| 173 | Red Fish Room | 347* | 5.79 | 403 | 6.71 | 56 |
| 174 | Caterpillar Room | 699 | 11.65 | 698* | 11.63 | -1 |
| 175 | Red Brinstar Elevator Room | 150* | 2.5 | 154 | 2.56 | 4 |
| 176 | Crateria Kihunter Room | 245 | 4.08 | 242* | 4.04 | -3 |
| 177 | Crateria Tube | 24 | 0.4 | 24 | 0.4 | 0 |
| 178 | Landing Site | 232 | 3.86 | 232 | 3.86 | 0 |
| 179 | Parlor | 287 | 4.79 | 194* | 3.23 | -93 |
| 180 | Terminator Room | 226 | 3.76 | 194* | 3.23 | -32 |
| 181 | Green Pirates Shaft | 429 | 7.15 | 428* | 7.14 | -1 |
| 182 | Statues Hallway | 188* | 3.14 | 191 | 3.18 | 3 |
| 183 | Statues Room | 3070 | 51.17 | 3064* | 51.07 | -6 |
| 184 | Tourian First Room | 596* | 9.93 | 599 | 9.98 | 3 |
| 185 | Flatroids | 460* | 7.67 | 620 | 10.33 | 160 |
| 186 | Walkie-Talkie | 205* | 3.41 | 262 | 4.36 | 57 |
| 187 | Laser Gun | 394* | 6.56 | 484 | 8.07 | 90 |
| 188 | Judgment | 414 | 6.9 | 376* | 6.27 | -38 |
| 189 | Blue Hopper Room | 109* | 1.81 | 112 | 1.86 | 3 |
| 190 | Dust Torizo Room | 103 | 1.71 | 103 | 1.71 | 0 |
| 191 | Big Boy Room | 1316* | 21.93 | 1386 | 23.1 | 70 |
| 192 | Seaweed Room | 117 | 1.95 | 115* | 1.91 | -2 |
| 193 | Tourian Eye Door Room | 424* | 7.07 | 426 | 7.1 | 2 |
| 194 | Rinka Shaft | 1015* | 16.91 | 1040 | 17.34 | 25 |
| 195 | Mother Brain Room | 14483* | 241.39 | 14773 | 246.21 | 290 |
| 196 | Door Stuck | 123 | 2.05 | 117* | 1.95 | -6 |
| 197 | Plinko Room | 66* | 1.1 | 99 | 1.65 | 33 |
| 198 | Tourian Runway | 362* | 6.04 | 368 | 6.14 | 6 |
| 199 | Leodox Room | 956* | 15.94 | 1001 | 16.69 | 45 |
| 200 | Climb | 319 | 5.31 | 319 | 5.31 | 0 |
| 201 | Parlor | 539 | 8.99 | 520* | 8.67 | -19 |
| 202 | Landing Site | 862 | 14.36 | 814* | 13.56 | -48 |
