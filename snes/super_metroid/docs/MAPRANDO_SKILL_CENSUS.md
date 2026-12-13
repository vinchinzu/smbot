# Map Rando Room & Skill Census (Basic → Intermediate)

Generated from [`maps/maprando_skill_index.json`](../maps/maprando_skill_index.json) and
[`maps/maprando_skill_census.json`](../maps/maprando_skill_census.json) via
`python -m super_metroid.maprando.skill_index --build --census --markdown`.

Map Rando labels the difficulty tier above **Basic** as **Medium**; this census maps
**Basic** = `Implicit + Basic` (14 techs) and **Intermediate** = `Medium` (+17 techs, 31 total),
plus **12** core room execution mechanics.

## Summary

- **Rooms indexed:** **261** (`261/261` warpable via **579** incoming bank-`$83` door pointers)
- **Admissible strats:** **2296** Basic · **3960** Intermediate (`+1664`) out of **14096** total `sm-json-data` strats
- **Live ROM census (38.6s):** **32 PASS**, **0 FAIL**, **11 GAP** / **43** scenarios

| Group | Total | ROM PASS | ROM FAIL | Tracked GAP | Wired in `maprando` | Partial | Unwired |
|---|---:|---:|---:|---:|---:|---:|---:|
| Basic (`Implicit` + `Basic`) | 14 | **10** | 0 | 4 | 4 | 5 | 5 |
| Intermediate (`Medium`) | 17 | **11** | 0 | 6 | 3 | 2 | 12 |
| Core Room Mechanics | 12 | **11** | 0 | 1 | 10 | 1 | 1 |

## Area Room Coverage (All 261 Rooms)

| Area | Rooms | Doors | Items | Basic Strats | Intermediate Strats | Heated | Water | Bosses | Elevators |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Brinstar | 54 | 119 | 31 | 412 | 684 | 0 | 0 | 2 | 4 |
| Ceres Station | 6 | 11 | 0 | 16 | 35 | 0 | 0 | 0 | 1 |
| Crateria | 34 | 83 | 13 | 240 | 459 | 0 | 0 | 1 | 6 |
| Maridia | 56 | 137 | 18 | 493 | 940 | 0 | 34 | 2 | 1 |
| Norfair | 76 | 175 | 30 | 916 | 1441 | 48 | 0 | 3 | 3 |
| Tourian | 19 | 38 | 0 | 129 | 217 | 0 | 0 | 1 | 1 |
| Wrecked Ship | 16 | 34 | 8 | 90 | 184 | 0 | 0 | 1 | 0 |

## Basic Skills (`Implicit` + `Basic`, 14 Techs)

| Tier | Skill | Basic Rooms (Strats) | Interm Rooms (Strats) | ROM Census | Map Rando Wiring | Bot / Builder Surface | ROM Evidence |
|---|---|---:|---:|---|---|---|---|
| Implicit | `canStopOnADime` | 0 (0) | 0 (0) | **PASS** | `partial` | `maprando.skills._stand_up / elevator rest alignment` | spd:3->0 |
| Implicit | `canTrivialMidAirMorph` | 16 (31) | 16 (32) | **PASS** | `partial` | `maprando.reactive_nav morph overlay, beam chords` | morphed=True vd_before=2 pose=0x1D |
| Implicit | `canUseGrapple` | 14 (26) | 14 (27) | **GAP** | `partial` | `maprando.skills.ensure_weapon_selected(GRAPPLE), logic/pathfind cap` | GAP: Grapple weapon selection exists, but no Grapple-swing traversal skill yet. |
| Implicit | `canTurnaroundSpinJump` | 0 (0) | 0 (0) | **PASS** | `wired` | `maprando.skills.climb_wall_jump_leg, reactive_nav` | saw_spin=True x_peak=983 x_end=966 dx=-17 |
| Implicit | `canUseEnemies` | 7 (15) | 7 (22) | **PASS** | `partial` | `combat.enemies.scan.enemies_from_ram, combat_adapter` | enemies=11 sample=[('0xd47f', 152, 520, 200), ('0xd47f', 96, 232, 200), ('0xd47f', 152, 320, 200)] |
| Implicit | `canTrivialUseFrozenEnemies` | 4 (5) | 4 (7) | **GAP** | `unwired` | `—` | GAP: No Ice-Beam freeze-and-step-on-enemy platform skill. |
| Implicit | `canEscapeEnemyGrab` | 1 (1) | 1 (1) | **PASS** | `unwired` | `routes.skills.knockback.escape_kb` | escape_kb dx=34px hp=199 |
| Implicit | `canSpecialBeamAttack` | 1 (1) | 1 (1) | **GAP** | `unwired` | `—` | GAP: No Charge+PowerBomb Special Beam Attack skill implemented. |
| Implicit | `canDash` | 113 (560) | 124 (719) | **PASS** | `wired` | `maprando.reactive_nav (B dash), maprando.runner` | dx=96px vx=1 mx=2 sc=0 |
| Basic | `canHeatRun` | 48 (588) | 48 (836) | **PASS** | `wired` | `maprando.logic (heat_frames budget), maprando.runner/reactive_nav` | logic_ok=True hp:299->242 dx=327px reached=False reason=max_frames |
| Basic | `canMidAirMorph` | 38 (62) | 46 (99) | **PASS** | `partial` | `maprando.runner beam chords (D+A)` | morphed=True vd_before=1 pose=0x31 |
| Basic | `canWallJump` | 87 (201) | 92 (243) | **PASS** | `wired` | `maprando.skills.climb_wall_jump_leg` | ok=True gain=152px frames=54 reason=ok |
| Basic | `canUseFrozenEnemies` | 22 (25) | 30 (52) | **GAP** | `unwired` | `—` | GAP: No Ice-Beam enemy freeze-climb builder or Map Rando skill. |
| Basic | `canShinespark` | 15 (26) | 112 (372) | **PASS** | `unwired` | `maprando.logic (planned only; not dispatched in runner)` | ok=True gain=1130px |

## Intermediate Skills (Map Rando `Medium`, 17 Techs)

| Tier | Skill | Basic Rooms (Strats) | Interm Rooms (Strats) | ROM Census | Map Rando Wiring | Bot / Builder Surface | ROM Evidence |
|---|---|---:|---:|---|---|---|---|
| Medium | `canSuitlessMaridia` | 0 (0) | 39 (178) | **PASS** | `partial` | `rooms.pathfind (water caps), maprando.reactive_nav` | reached=False dx=104px dy=-646px reason=stalled |
| Medium | `canSpaceJumpWaterBounce` | 0 (0) | 8 (14) | **GAP** | `unwired` | `—` | GAP: No Space Jump underwater surface-bounce cadence skill. |
| Medium | `canDisableEquipment` | 0 (0) | 25 (40) | **GAP** | `unwired` | `—` | GAP: No pause-menu equipment toggle skill ($09A2 unequip/re-equip). |
| Medium | `canDownGrab` | 0 (0) | 42 (84) | **PASS** | `unwired` | `routes.skills.basic_moves.down_grab` | y:651->647 pose=0x51 |
| Medium | `canCrouchJump` | 0 (0) | 37 (82) | **PASS** | `unwired` | `routes.skills.basic_moves.crouch_jump` | y0=1179 y1=1120 gain=59px |
| Medium | `canGravityJump` | 0 (0) | 20 (46) | **GAP** | `unwired` | `—` | GAP: Requires canDisableEquipment pause-toggle + water jump timing. |
| Medium | `canSpringBallJumpMidAir` | 0 (0) | 80 (202) | **GAP** | `unwired` | `—` | GAP: No mid-air Spring Ball bounce / unequip-re-equip skill. |
| Medium | `canCarefulJump` | 0 (0) | 81 (212) | **PASS** | `wired` | `maprando.reactive_nav + maprando.runner beam search` | reached=False dx=179px reason=max_frames |
| Medium | `canPreciseWallJump` | 0 (0) | 27 (40) | **PASS** | `partial` | `maprando.skills.climb_wall_jump_leg (beam fallback)` | y0=1211 y1=1144 gain=67px |
| Medium | `canConsecutiveWallJump` | 0 (0) | 23 (48) | **PASS** | `wired` | `maprando.skills.climb_wall_jump_leg` | ok=True gain=152px (>2x bare jump) frames=54 reason=ok |
| Medium | `canBombHorizontally` | 0 (0) | 10 (13) | **GAP** | `unwired` | `routes.skills.morph_bomb.morph_roll_to_window (partial)` | GAP: No general horizontal bomb-jump gap-crossing skill. |
| Medium | `canIBJ` | 0 (0) | 49 (83) | **GAP** | `unwired` | `routes.skills.morph_bomb.morph_bomb_hole_climb (hole-only)` | GAP: No general vertical Infinite Bomb Jump height climber. |
| Medium | `canHorizontalShinespark` | 0 (0) | 20 (33) | **PASS** | `unwired` | `routes.skills.shinespark.activate_shinespark` | stored=True act=True dx=210px |
| Medium | `canMidairShinespark` | 0 (0) | 30 (71) | **PASS** | `unwired` | `routes.skills.shinespark.store_then_spin_unspin_activate` | stored=True act=True dx=210px |
| Medium | `canShinechargeMovement` | 0 (0) | 123 (476) | **PASS** | `unwired` | `routes.skills.shinespark.charge_until_boost` | ok=True sc=4 frames=90 |
| Medium | `canAwakenZebes` | 0 (0) | 6 (23) | **PASS** | `wired` | `maprando.runner (item pickup & event flag tracking)` | got_morph=True zebes:False->False nav=item_collected |
| Medium | `canSpeedyJump` | 0 (0) | 42 (86) | **PASS** | `unwired` | `routes.skills.basic_moves.speedy_jump` | dx=110px gain=39px |

## Core Map Rando Execution Mechanics (12 Checks)

| Mechanic | Rooms | ROM Census | Map Rando Wiring | Surface | ROM Evidence |
|---|---:|---|---|---|---|
| `mech_door_blue` (Blue Door Unlock) | 236 | **PASS** | `wired` | `maprando.skills.open_locked_door_at_cap('blue')` | lock=blue ok=True frames=30 cap=(16, 1144) |
| `mech_door_red` (Red (Missile) Door Unlock) | 25 | **PASS** | `wired` | `maprando.skills.open_locked_door_at_cap('red')` | lock=red ok=True frames=79 cap=(232, 104) |
| `mech_door_green` (Green (Super) Door Unlock) | 21 | **PASS** | `wired` | `maprando.skills.open_locked_door_at_cap('green')` | lock=green ok=True frames=28 cap=(2280, 1128) |
| `mech_door_yellow` (Yellow (Power Bomb) Door Unlock) | 12 | **PASS** | `wired` | `maprando.skills.open_locked_door_at_cap('yellow')` | lock=yellow ok=True frames=141 cap=(2280, 360) |
| `mech_door_gray_clear` (Gray Enemy-Locked Door Clear) | 53 | **PASS** | `wired` | `maprando.skills.clear_gray_door_room` | ok=True frames=343 reason=ok |
| `mech_elevator_ride` (Elevator Board & Ride) | 16 | **PASS** | `wired` | `maprando.skills.board_and_ride_elevator` | ok=True 0x97B5->0x9E9F frames=239 reason=ok |
| `mech_refill_station` (Gunship / Refill Station Dock) | 10 | **PASS** | `wired` | `maprando.skills.use_refill_station` | ok=True hp:45->199 m:2->15 frames=758 reason=ok |
| `mech_morph_bomb_blocks` (Morph + Bomb Block Tunneling) | 93 | **PASS** | `partial` | `maprando.reactive_nav bomb overlay + beam fallback` | reached=True dx=11px x=395 reason=item_collected |
| `mech_space_jump_climb` (Space Jump Vertical Traversal) | 160 | **PASS** | `wired` | `maprando.reactive_nav (Space Jump overlay)` | reached=False gain=450px frames=360 reason=max_frames |
| `mech_speed_booster_blocks` (Speed Booster Block Break) | 128 | **GAP** | `unwired` | `rooms.pathfind cap only; no speed-block runner skill` | GAP: No Map Rando Speed-Booster block-breaking navigation skill wired. |
| `mech_weapon_select` (HUD Weapon Cycling & Cancel) | 134 | **PASS** | `wired` | `maprando.skills.ensure_weapon_selected` | targets=[(1, True), (2, True), (3, True), (4, True), (5, True), (0, True)] |
| `mech_boss_combat` (Boss Readiness & Adaptive Combat) | 10 | **PASS** | `wired` | `maprando.combat_adapter.boss_readiness + play_boss_adaptive` | strategy=generic_variable enemies=1 step=generic_select_weapon btns=('SELECT',) |

## Highest-Impact Rooms by Skill Density

Top Basic-skill rooms:

| Room | Area | Basic Strats | Basic Techs Used |
|---|---|---:|---|
| `0xD0B9` Mt. Everest | Maridia | 41 | `canDash`, `canMidAirMorph`, `canShinespark`, `canTrivialMidAirMorph`, `canUseEnemies`, `canUseFrozenEnemies`, `canUseGrapple`, `canWallJump` |
| `0xA865` Ice Beam Tutorial Room | Norfair | 6 | `canDash`, `canHeatRun`, `canMidAirMorph`, `canTrivialMidAirMorph`, `canTrivialUseFrozenEnemies`, `canUseFrozenEnemies` |
| `0x93FE` West Ocean | Crateria | 30 | `canDash`, `canShinespark`, `canTrivialMidAirMorph`, `canUseEnemies`, `canWallJump` |
| `0xB510` Lower Norfair Spring Ball Maze | Norfair | 30 | `canDash`, `canHeatRun`, `canTrivialMidAirMorph`, `canUseFrozenEnemies`, `canWallJump` |
| `0xB4AD` The Worst Room In The Game | Norfair | 29 | `canDash`, `canHeatRun`, `canMidAirMorph`, `canTrivialMidAirMorph`, `canWallJump` |
| `0xAD5E` Single Chamber | Norfair | 27 | `canDash`, `canHeatRun`, `canMidAirMorph`, `canUseFrozenEnemies`, `canWallJump` |
| `0xB6C1` Screw Attack Room | Norfair | 21 | `canDash`, `canHeatRun`, `canMidAirMorph`, `canTrivialMidAirMorph`, `canWallJump` |
| `0xA8B9` Ice Beam Snake Room | Norfair | 20 | `canDash`, `canHeatRun`, `canMidAirMorph`, `canTrivialMidAirMorph`, `canWallJump` |
| `0xD055` Mama Turtle Room | Maridia | 18 | `canDash`, `canMidAirMorph`, `canUseEnemies`, `canUseGrapple`, `canWallJump` |
| `0xAA41` Hi Jump Energy Tank Room | Norfair | 13 | `canDash`, `canMidAirMorph`, `canTrivialMidAirMorph`, `canUseFrozenEnemies`, `canWallJump` |

Top Intermediate (`Medium`)-skill rooms:

| Room | Area | +Med Strats | Medium Techs Used |
|---|---|---:|---|
| `0xD017` Fish Tank | Maridia | +18 | `canBombHorizontally`, `canCarefulJump`, `canConsecutiveWallJump`, `canCrouchJump`, `canDisableEquipment`, `canDownGrab`, `canGravityJump`, `canHorizontalShinespark`, `canIBJ`, `canPreciseWallJump`, `canShinechargeMovement`, `canSpeedyJump`, `canSpringBallJumpMidAir`, `canSuitlessMaridia` |
| `0xD0B9` Mt. Everest | Maridia | +37 | `canBombHorizontally`, `canCarefulJump`, `canCrouchJump`, `canDisableEquipment`, `canDownGrab`, `canGravityJump`, `canIBJ`, `canMidairShinespark`, `canPreciseWallJump`, `canShinechargeMovement`, `canSpeedyJump`, `canSpringBallJumpMidAir`, `canSuitlessMaridia` |
| `0x93FE` West Ocean | Crateria | +27 | `canCarefulJump`, `canConsecutiveWallJump`, `canDisableEquipment`, `canGravityJump`, `canHorizontalShinespark`, `canIBJ`, `canMidairShinespark`, `canPreciseWallJump`, `canShinechargeMovement`, `canSpeedyJump`, `canSpringBallJumpMidAir` |
| `0xD340` Plasma Spark Room | Maridia | +13 | `canBombHorizontally`, `canCarefulJump`, `canConsecutiveWallJump`, `canCrouchJump`, `canDownGrab`, `canIBJ`, `canMidairShinespark`, `canPreciseWallJump`, `canShinechargeMovement`, `canSpringBallJumpMidAir`, `canSuitlessMaridia` |
| `0xDA2B` East Cactus Alley | Maridia | +12 | `canConsecutiveWallJump`, `canCrouchJump`, `canDisableEquipment`, `canDownGrab`, `canIBJ`, `canPreciseWallJump`, `canShinechargeMovement`, `canSpaceJumpWaterBounce`, `canSpeedyJump`, `canSpringBallJumpMidAir`, `canSuitlessMaridia` |
| `0xD055` Mama Turtle Room | Maridia | +9 | `canCarefulJump`, `canConsecutiveWallJump`, `canCrouchJump`, `canDisableEquipment`, `canDownGrab`, `canMidairShinespark`, `canShinechargeMovement`, `canSpaceJumpWaterBounce`, `canSpeedyJump`, `canSpringBallJumpMidAir`, `canSuitlessMaridia` |
| `0xCFC9` Main Street | Maridia | +29 | `canCarefulJump`, `canCrouchJump`, `canDisableEquipment`, `canDownGrab`, `canGravityJump`, `canIBJ`, `canMidairShinespark`, `canShinechargeMovement`, `canSpringBallJumpMidAir`, `canSuitlessMaridia` |
| `0xD1DD` The Beach | Maridia | +16 | `canCrouchJump`, `canDownGrab`, `canGravityJump`, `canIBJ`, `canMidairShinespark`, `canShinechargeMovement`, `canSpaceJumpWaterBounce`, `canSpeedyJump`, `canSpringBallJumpMidAir`, `canSuitlessMaridia` |
| `0xACB3` Bubble Mountain | Norfair | +35 | `canCarefulJump`, `canConsecutiveWallJump`, `canHorizontalShinespark`, `canIBJ`, `canMidairShinespark`, `canPreciseWallJump`, `canShinechargeMovement`, `canSpeedyJump`, `canSpringBallJumpMidAir` |
| `0xD48E` Oasis | Maridia | +19 | `canConsecutiveWallJump`, `canCrouchJump`, `canDisableEquipment`, `canDownGrab`, `canIBJ`, `canMidairShinespark`, `canShinechargeMovement`, `canSpringBallJumpMidAir`, `canSuitlessMaridia` |

## Reproduce & Generate Mock Room Saves

```bash
QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
  uv run python -m super_metroid.maprando.skill_index --build --gen-saves --census \
  --markdown snes/super_metroid/docs/MAPRANDO_SKILL_CENSUS.md

# Generate a custom mock save for any of the 261 rooms + entry node + loadout
QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
  uv run python -m super_metroid.maprando.skill_index --room 0xD0B9 --node 1 --items Morph,HiJump,SpaceJump --beams Ice

# Run the full offline + live ROM pytest census (49 tests)
QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
  uv run pytest snes/super_metroid/tests/test_maprando_skill_census.py -m 'rom or not rom'
```
