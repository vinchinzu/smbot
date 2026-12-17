"""Flexible, swappable Route Policy & Skill Registry for Clean speed work.

Lets the user or agent swap any segment or row-range between:
  - ``tape``     — exact verified baseline master-tape buttons (instant rollback)
  - ``skill``    — live controller by registry name or module path
  - ``override`` — searched ``.npz`` button sequence

Local A/B tests cache the chosen tape's natural predecessor states by tape
digest. Full-run policy builds write a new candidate stem and prove it from
power-on via ``replay_tape_chain``.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from super_metroid.paths import GAME_DIR, SCRATCH_STATE_DIR, SHARED_ROM, VANILLA_ROM_SHA1
from super_metroid.routes.leg_plan import LegPlan, check_leg_leave
from super_metroid.splice.benchmark import FPS_CONVENTION, checkpoint_dir_for, format_rta, save_checkpoint

PROFILES_DIR = GAME_DIR / "policies" / "route_profiles"


@dataclass(frozen=True)
class SkillEntry:
    """One named, reusable Skill callable."""

    skill_id: str
    module: str
    func: str
    description: str
    restore_free: bool = True

    def load(self) -> Callable[[Any], Any]:
        return getattr(importlib.import_module(self.module), self.func)


# Central registry of RAM-driven Skills available to route policies.
# Spec tuple: (skill_id, "rel.module:func", description) or (..., restore_free).
_SKILL_SPECS: tuple[tuple[Any, ...], ...] = (
    ('ceres.falling_through_ridley', 'routes.kpdr.ceres.outbound:play_ceres_falling_through_ridley', 'Falling Tile through Ridley tail tank to the return Magnet Stairs'),
    ('ceres.elevator_out', 'routes.kpdr.ceres.searched:play_ceres_elevator_out', 'Ceres Elevator outbound (0xDF45 -> 0xDF8D) TAS spinning moonfall'),
    ('ceres.falling_out', 'routes.kpdr.ceres.searched:play_ceres_falling_out', 'Falling Tile outbound (0xDF8D -> 0xDFD7) searched magnet-feet line'),
    ('ceres.magnet_out', 'routes.kpdr.ceres.searched:play_ceres_magnet_out', 'Magnet Stairs outbound (0xDFD7 -> 0xE021) searched TAS descent'),
    ('ceres.scientist_out', 'routes.kpdr.ceres.searched:play_ceres_scientist_out', 'Dead Scientist outbound (0xE021 -> 0xE06B) shutter-paced L-pump dash'),
    ('ceres.flat_out', 'routes.kpdr.ceres.searched:play_ceres_flat_out', '58 Escape outbound (0xE06B -> 0xE0B5) shutter-paced L-pump dash'),
    ('ceres.ridley_fast', 'routes.kpdr.ceres.searched:play_ceres_ridley', 'Ceres Ridley (0xE0B5 -> 0xE06B) 96f tail-tank + west-ledge exit'),
    ('ceres.flat_return', 'routes.kpdr.ceres.searched:play_ceres_flat_return', '58 Escape return (0xE06B -> 0xE021) shutter-paced L-pump dash'),
    ('ceres.scientist_return', 'routes.kpdr.ceres.searched:play_ceres_scientist_return', 'Dead Scientist return (0xE021 -> 0xDFD7) shutter-paced L-pump dash'),
    ('ceres.magnet_return', 'routes.kpdr.ceres.searched:play_ceres_magnet_return', 'Magnet Stairs return (0xDFD7 -> 0xDF8D) searched climb with shutter watch'),
    ('ceres.falling_return', 'routes.kpdr.ceres.searched:play_ceres_falling_return', 'Falling Tile return (0xDF8D -> 0xDF45) d-boost into fast spin entry'),
    ('ceres.elevator_to_landing', 'routes.kpdr.ceres.searched:play_ceres_elevator_return', 'Ceres Elevator return (0xDF45 -> 0x91F8) searched 6-WJ central chimney climb'),
    ('brinstar.construction_return_beam', 'routes.kpdr.early_spine:play_construction_return_beam', 'Construction Zone (0x9F11 -> 0x9E9F) beam legs back from the First Missile door'),
    ('crateria.landing_to_parlor_fast', 'routes.kpdr.early_spine:play_landing_to_parlor_fast', 'Landing Site (0x91F8 -> 0x92FD) reactive west dash with diagonal pre-open shot and carried exit'),
    ('crateria.flyway_to_parlor_fast', 'routes.kpdr.early_spine:play_flyway_to_parlor_fast', 'Flyway (0x9879 -> 0x92FD) arm-pump west dash with diagonal pre-open shot, short-hop, and carried exit'),
    ('crateria.parlor_walljump_to_terminator', 'routes.kpdr.crateria.alcatraz_escape:play_parlor_walljump_to_terminator', 'Post-Bombs Parlor (0x92FD -> 0x990D): wall-jump the Alcatraz chute, bomb the corridor wall'),
    ('crateria.parlor_alcatraz_beam', 'routes.kpdr.crateria.alcatraz_escape:play_parlor_alcatraz_beam', 'Beam legs up the post-Bombs chute, through the bomb wall to Terminator'),
    ('crateria.parlor_alcatraz_tas', 'routes.kpdr.crateria.alcatraz_escape:play_parlor_alcatraz_tas', 'Post-Bombs Parlor (0x92FD -> 0x990D) 4010M TAS-follow chute climb + fast bomb-wall Finish (beam fallback)'),
    ('crateria.parlor_climb_to_flyway', 'routes.kpdr.crateria.parlor_descent:play_parlor_climb_to_flyway', 'Beam legs from the Climb hatch over the Parlor into Flyway'),
    ('crateria.parlor_climb_to_flyway_tas', 'routes.kpdr.crateria.parlor_descent:play_parlor_climb_to_flyway_tas', 'Parlor from Climb hatch to Flyway (0x92FD -> 0x9879) via Sniq 3653M TAS-follow (beam fallback)'),
    ('crateria.bombs_pickup', 'combat.bomb_torizo:play_bomb_torizo_pickup', 'Bombs pickup from the Flyway entry'),
    ('crateria.climb_ascent', 'routes.kpdr.crateria.climb_descent:play_climb_to_parlor', 'Climb from Pit via the platforms and ceiling hatch'),
    ('crateria.pit_return_tas', 'routes.kpdr.early_spine:play_pit_return_tas', 'Pit Room return to Climb (0x975C -> 0x96BA) via Sniq 3653M TAS-follow + Missile recovery (clear_room fallback)'),
    ('crateria.climb_return_tas', 'routes.kpdr.crateria.climb_descent:play_climb_return_tas', 'Climb from Pit to Parlor (0x96BA -> 0x92FD) via Sniq 3653M TAS-follow (ledge fallback)'),
    ('crateria.flyway_to_bomb_torizo_fast', 'combat.bomb_torizo:play_flyway_to_bomb_torizo_fast', 'Flyway east arm-pump dash, air-select Missiles, and early pink-hatch clear to Bomb Torizo'),
    ('crateria.bomb_torizo', 'combat.bomb_torizo:play_bomb_torizo_fast_leave', 'Bomb Torizo RNG-adaptive 1-cycle fight and fast Flyway exit'),
    ('crateria.bomb_torizo_room', 'combat.bomb_torizo:play_bomb_torizo_room', 'Bomb Torizo full room (0x9804 -> 0x9879): TAS arm-pump pickup, E=99 wakeup, RNG-adaptive 1-cycle kill, death-drop sweep, TAS exit'),
    ('brinstar.green_pirates_to_mushrooms', 'routes.kpdr.brinstar.early_brinstar:play_green_pirates_to_mushrooms', 'Green Pirates Shaft (0x99BD -> 0x9969) state-relative zigzag descent to Lower Mushrooms'),
    ('brinstar.green_pirates_to_main_shaft', 'routes.kpdr.brinstar.early_brinstar:play_green_pirates_to_main_shaft', 'Green Pirates Shaft -> Lower Mushrooms -> Green Brinstar Elevator -> Main Shaft (0x99BD -> 0x9AD9)'),
    ('brinstar.dachora_to_big_pink', 'routes.kpdr.brinstar.early_brinstar:play_dachora_to_big_pink', 'Dachora Room (0x9CB3 -> 0x9D19) reactive sprint, bomb wall, and Big Pink exit'),
    ('brinstar.dachora_to_big_pink_fast', 'routes.kpdr.brinstar.early_brinstar:play_dachora_to_big_pink_fast', 'Dachora Room (0x9CB3 -> 0x9D19): beam sprint, rhythmic bomb wall, beam door leg', False),
    ('brinstar.charge_fast', 'routes.kpdr.brinstar.pink_to_ghz:play_dachora_entry_charge_fast', 'Big Pink from Dachora: fast beam descent, single-bomb Charge chute, beam climb & Super exit to GHZ', False),
    ('brinstar.post_charge_to_warehouse', 'routes.kpdr.brinstar.early_brinstar:play_post_charge_to_warehouse', 'GHZ -> Noob Bridge -> Red Tower -> Skree Boost -> Spazer -> Warehouse Entrance (0x9E52 -> 0xA6A1, skips Sloaters when healthy)'),
    ('brinstar.post_charge_to_warehouse_searched_pits', 'routes.kpdr.brinstar.early_brinstar:play_post_charge_to_warehouse_searched_pits', 'No-Spazer Charge to Warehouse with a beam leg over the Below Spazer pits'),
    ('brinstar.post_charge_to_warehouse_no_spazer', 'routes.kpdr.brinstar.early_brinstar:play_post_charge_to_warehouse_no_spazer', 'Opt-in WIP: GHZ -> Warehouse Entrance (0x9E52 -> 0xA6A1) skipping both Sloaters refill and Spazer Beam'),
    ('kraid.warehouse_direct', 'routes.kpdr.kraid.to_kraid:play_warehouse_to_zeela_without_hijump', 'Warehouse Entrance to Zeela on one Super and a wall jump'),
    ('kraid.zeela_to_kihunter_clean', 'routes.kpdr.kraid.to_kraid:play_zeela_to_kihunter_clean', 'Tile-driven Zeela Room descent and ceiling-door entry to Warehouse Kihunter (0xA471 -> 0xA4DA)'),
    ('kraid.kihunter_to_baby', 'routes.kpdr.kraid.to_kraid:play_kihunter_to_baby_kraid', 'Warehouse Kihunter floor drop to Baby Kraid Room (0xA4DA -> 0xA521)'),
    ('kraid.baby_kraid_to_eye_clean', 'routes.kpdr.kraid.from_kraid:play_baby_kraid_to_eye_clean', 'Charge-only reactive Baby Kraid Room eastbound clear and drop harvest (0xA521 -> 0xA56B)'),
    ('kraid.baby_kraid_return_clean', 'routes.kpdr.kraid.from_kraid:play_baby_kraid_return_clean', 'Charge-only reactive Baby Kraid Room westbound return clear and drop harvest (0xA521 -> 0xA4DA)'),
    ('kraid.eye_door_direct', 'routes.kpdr.kraid.to_kraid:play_eye_to_kraid_no_hijump', 'Kraid Eye Door Room crossing and one-Super eye open without Hi-Jump'),
    ('kraid.eye_door_reactive', 'routes.kpdr.kraid.to_kraid:play_eye_to_kraid_reactive', 'State-driven Kraid Eye Door Room crossing and PLM-gated 1-Super eye open (no Hi-Jump/Spazer)'),
    ('kraid.eye_door_searched', 'routes.kpdr.kraid.to_kraid:play_eye_to_kraid_searched', 'Beam-searched Eye Door crossing from any entry frame, one-Super eye open (no entry delay)'),
    ('kraid.quick_kill_no_hijump', 'combat.kraid:play_kraid_quick_kill_no_hijump', 'Restore-free Charge (with or without Spazer) + 3 Supers + 1 Missile Phase-1 Kraid quick kill and Varia exit'),
    ('kraid.adaptive_kill', 'combat.kraid:play_kraid_adaptive_kill', 'Searched Phase-1 Kraid kill from any entry frame, death-drop sweep, Varia exit (no entry delay)'),
    ('kraid.varia_collect', 'combat.kraid:play_varia_collect_state', 'Varia Suit pickup in 0xA6E2'),
    ('kraid.varia_collect_prompt', 'routes.kpdr.kraid.varia_return:play_varia_collect_prompt', 'Varia pickup that closes the message box on the first accepted frame'),
    ('kraid.varia_to_kraid_searched', 'routes.kpdr.kraid.varia_return:play_varia_to_kraid_searched', 'Beam-searched Varia Suit Room exit (door shot on approach, no staging)'),
    ('kraid.kraid_to_eye_searched', 'routes.kpdr.kraid.varia_return:play_kraid_to_eye_searched', "Beam-searched return across dead Kraid's room to the Eye Door Room"),
    ('kraid.kraid_to_eye_return', 'routes.kpdr.kraid.varia_return:play_kraid_to_eye_return', 'Kraid Room -> Eye Door Room return (0xA59F -> 0xA56B)'),
    ('kraid.eye_to_baby_return', 'routes.kpdr.kraid.from_kraid:play_eye_to_baby_return', 'Eye Door Room -> Baby Kraid Room return (0xA56B -> 0xA521)'),
    ('kraid.eye_to_baby_tas', 'routes.kpdr.tas_rooms:play_eye_to_baby_tas', 'Eye Door Room -> Baby Kraid Room following the 100% movie (0xA56B -> 0xA521)'),
    ('kraid.baby_kraid_return_tas', 'routes.kpdr.tas_rooms:play_baby_kraid_return_tas', 'Baby Kraid Room westbound clear following the 100% movie (0xA521 -> 0xA4DA)'),
    ('kraid.kihunter_return_tas', 'routes.kpdr.tas_rooms:play_kihunter_return_tas', 'Warehouse Kihunter Room return following the 100% movie (0xA4DA -> 0xA471)'),
    ('kraid.zeela_to_etank_tas', 'routes.kpdr.tas_rooms:play_zeela_to_etank_tas', 'Zeela Room into the Energy Tank Room following the 100% movie (0xA471 -> 0xA4B1)'),
    ('kraid.kihunter_return', 'routes.kpdr.kraid.to_kraid:play_kihunter_return_no_hijump', 'Warehouse Kihunter Room return via wall-jump and fast IBJ without Hi-Jump'),
    ('kraid.kihunter_return_clean', 'routes.kpdr.kraid.from_kraid:play_kihunter_return_clean', 'Warehouse Kihunter Room return via wall-jump and settled/retried IBJ (0xA4DA -> 0xA471)'),
    ('kraid.zeela_to_etank_clean', 'routes.kpdr.kraid.from_kraid:play_zeela_to_etank_clean', 'Zeela Room lower morph roll into Warehouse Energy Tank Room (0xA471 -> 0xA4B1)'),
    ('kraid.warehouse_etank', 'routes.kpdr.kraid.to_kraid:play_warehouse_etank', 'Warehouse Energy Tank Room (0xA4B1 -> 0xA471) bomb-clear and E-Tank pickup preserving ammo'),
    ('kraid.zeela_return', 'routes.kpdr.kraid.to_kraid:play_zeela_return_no_hijump', 'Warehouse Zeela Room climb to Warehouse Entrance without Hi-Jump'),
    ('kraid.zeela_return_clean', 'routes.kpdr.kraid.from_kraid:play_zeela_return_clean', 'Warehouse Zeela Room return climb with tile-verified r10 c2 clear and wall-kick retry (no Spazer)'),
    ('kraid.warehouse_to_business', 'routes.kpdr.kraid.to_kraid:play_warehouse_to_business_no_hijump', 'Warehouse Entrance right-ledge return to Business Center via col-18 wall-kick without Hi-Jump'),
    ('norfair.business_hijump_to_cathedral', 'routes.kpdr.norfair.business_climb:play_business_hijump_to_cathedral', 'Post-Kraid Business Center -> Hi-Jump Boots (+E-Tank +Missile) -> Cathedral Entrance (0xA7DE -> 0xA7B3)'),
    ('norfair.business_hijump_to_cathedral_fast', 'routes.kpdr.kraid.return_hijump:play_business_hijump_to_cathedral_fast', 'Fast searched/reactive Hi-Jump (0xA7DE -> 0xA7B3): 5-Missile door, pass-1 Sova + gray-door unlock, prompt boxes, 1-bomb tunnel, searched BC climb'),
    ('norfair.cathedral_entrance_fast', 'routes.kpdr.norfair.rising_tide:play_cathedral_entrance_fast', 'Fast searched Cathedral Entrance (0xA7B3 -> 0xA788) with 5-Missile red door'),
    ('norfair.cathedral_fast', 'routes.kpdr.norfair.rising_tide:play_cathedral_fast', 'Fast searched Cathedral high-line crossing (0xA788 -> 0xAFA3), 1 Super on green door'),
    ('norfair.business_to_frog', 'routes.kpdr.norfair.business_frog:play_business_to_frog_save', 'Business Center elevator -> Frog Savestation direct drop (skips Map Room loop)'),
    ('norfair.business_to_ice_gate', 'routes.kpdr.norfair.business_frog:play_business_to_ice_gate', 'Business Center elevator -> Ice Beam Gate Room direct drop (skips 9-row wandering loop)'),
    ('norfair.bubble_to_bat_cave', 'routes.kpdr.norfair.to_bat_cave:play_bubble_to_bat_cave_clean', 'Bubble Mountain direct climb -> Bat Cave (1-Super Clean, skips double Save Room loop)'),
    ('norfair.bubble_to_bat_hijump_clean', 'routes.kpdr.norfair._to_bat_cave_mid:play_bubble_to_bat_hijump_clean', 'Bubble Mountain Hi-Jump climb + mid-top leap -> Bat Cave (1-Super Clean, skips double Save Room)'),
    ('norfair.bubble_to_bat_climb', 'routes.kpdr.norfair._to_bat_cave_mid:play_bubble_to_bat_climb', 'Bubble Mountain on searched wall-kick legs (run-up from the left shelf), 1-Super Bat Cave door'),
    ('norfair.bubble_to_bat_no_hijump', 'routes.kpdr.norfair.to_bat_cave:play_bubble_to_bat_no_hijump', 'Bubble Mountain direct climb -> Bat Cave without Hi-Jump (IBJ + WJ, skips double Save Room loop)'),
    ('norfair.cathedral_entrance_no_hijump', 'routes.kpdr.norfair.cathedral:play_cathedral_entrance_no_hijump', 'Cathedral Entrance crossing via mid-shelf IBJ (prefers 5 Missiles when available to save Supers)'),
    ('norfair.cathedral_hijump_clean', 'routes.kpdr.norfair.rising_tide:play_cathedral_hijump_clean', 'Cathedral Hi-Jump crossing with stalactite-safe hops and overhang recovery (0xA788 -> 0xAFA3)'),
    ('norfair.cathedral_no_hijump', 'routes.kpdr.norfair.cathedral:play_cathedral_no_hijump', 'Cathedral crossing without Hi-Jump spending one Super'),
    ('norfair.rising_tide_no_hijump', 'routes.kpdr.norfair.rising_tide:play_rising_tide_no_hijump', 'Rising Tide crossing without Hi-Jump via bottom morph tunnel'),
    ('norfair.bat_cave_to_speed_clean', 'routes.kpdr.norfair.to_speed:play_bat_cave_to_speed_clean', 'Tile-verified Charge-safe Bat Cave climb -> Speed Booster Hall (0xB07A -> 0xACF0)'),
    ('norfair.speed_hall_to_speed', 'routes.kpdr.norfair.to_speed:play_speed_hall_to_speed', 'Speed Booster Hall dash + 1-Super door + Speed Booster collect (0xACF0 -> 0xAD1B)'),
    ('norfair.speed_room_to_bat_cave', 'routes.kpdr.norfair.speed_return:play_speed_room_to_bat_cave', 'Speed Booster Room exit + reverse Speed Hall dash -> Bat Cave (0xAD1B -> 0xB07A)'),
    ('norfair.bubble_floor_exit', 'routes.kpdr.norfair.to_bat_cave:play_bubble_floor_exit', 'Bubble Mountain (0xACB3 -> 0xAEDF) reactive 1-PB floor exit without Spring Ball'),
    ('norfair.bat_cave_return', 'routes.kpdr.norfair.to_speed:play_bat_cave_return_farm', 'Bat Cave return (0xB07A -> 0xACB3) farming upper Gamets for M>=6 and S>=1'),
    ('norfair.bat_cave_return_clean', 'routes.kpdr.norfair.to_speed:play_bat_cave_return_clean', 'Bat Cave return (0xB07A -> 0xACB3) farming upper Gamets for Wave/Ice ammo + HP and pulsing lava exit'),
    ('norfair.bat_cave_return_five_supers', 'routes.kpdr.norfair.to_speed:play_bat_cave_return_five_supers', 'Bat Cave return (0xB07A -> 0xACB3) farming upper Gamets to S=5/5 for all five pre-Phantoon Super doors'),
    ('norfair.bat_cave_to_speed_fast', 'routes.kpdr.norfair.speed_return:play_bat_cave_to_speed_fast', 'Fast searched Bat Cave climb (0xB07A -> 0xACF0) shooting r17 c9 and r10 c10 while rising'),
    ('norfair.bubble_to_single', 'routes.kpdr.wave.bubble_to_single:play_bubble_to_single_chamber', 'Bubble Mountain -> Single Chamber (0xACB3 -> 0xAD5E)'),
    ('norfair.single_to_double', 'routes.kpdr.wave.single_to_double:play_single_to_double_chamber', 'Single Chamber -> Double Chamber (0xAD5E -> 0xADAD)'),
    ('norfair.double_to_wave', 'routes.kpdr.wave.double_to_wave:play_double_chamber_to_wave', 'Double Chamber -> Wave Beam Room collect (0xADAD -> 0xADDE)'),
    ('norfair.wave_to_double', 'routes.kpdr.wave.wave_to_double:play_wave_to_double_chamber', 'Wave Beam Room -> Double Chamber return (0xADDE -> 0xADAD)'),
    ('norfair.double_to_single', 'routes.kpdr.wave.double_to_single:play_double_to_single_chamber', 'Double Chamber -> Single Chamber return (0xADAD -> 0xAD5E)'),
    ('norfair.single_to_bubble', 'routes.kpdr.wave.single_to_bubble:play_single_to_bubble', 'Single Chamber -> Bubble Mountain return (0xAD5E -> 0xACB3)'),
    ('norfair.bubble_to_single_searched', 'routes.kpdr.wave.bubble_to_single:play_bubble_to_single_chamber_searched', 'Bubble Mountain -> Single Chamber on one searched drop (0xACB3 -> 0xAD5E)'),
    ('norfair.single_to_double_searched', 'routes.kpdr.wave.single_to_double:play_single_to_double_searched', 'Single Chamber -> Double Chamber on searched legs, one Super on the red door (0xAD5E -> 0xADAD)'),
    ('norfair.double_to_wave_searched', 'routes.kpdr.wave.double_to_wave:play_double_chamber_to_wave_searched', 'Double Chamber -> Wave collected: searched gate, running pack grab, wall kick, one Super'),
    ('norfair.wave_to_double_searched', 'routes.kpdr.wave.wave_to_double:play_wave_to_double_chamber_searched', 'Wave Beam Room -> Double Chamber on one searched leg (0xADDE -> 0xADAD)'),
    ('norfair.double_to_single_searched', 'routes.kpdr.wave.double_to_single:play_double_to_single_chamber_searched', 'Double Chamber return through the crumble column, no spike falls (0xADAD -> 0xAD5E)'),
    ('norfair.single_to_bubble_searched', 'routes.kpdr.wave.single_to_bubble:play_single_to_bubble_searched', 'Single Chamber climb back to Bubble Mountain on searched legs (0xAD5E -> 0xACB3)'),
    ('norfair.bubble_to_farm_after_wave', 'routes.kpdr.wave.bubble_to_farm:play_bubble_to_farm_after_wave', 'Bubble Mountain -> Farm: the old script behind a 15f enemy-phase wait (stopgap)'),
    ('norfair.bubble_to_farm_searched', 'routes.kpdr.wave.bubble_to_farm:play_bubble_to_farm_searched', 'Bubble Mountain -> Upper Norfair Farm via searched climb/drop, reactive bomb chambers, and beam door leg', False),
    ('norfair.bubble_to_farm', 'routes.kpdr.wave.bubble_to_farm:play_bubble_to_farm', 'Bubble Mountain -> Upper Norfair Farming Room (0xACB3 -> 0xAF72)'),
    ('norfair.farm_to_speedway', 'routes.kpdr.wave.farm_to_speedway:play_farm_to_speedway', 'Upper Norfair Farming Room -> Frog Speedway (0xAF72 -> 0xB106)'),
    ('norfair.speedway_to_frog', 'routes.kpdr.wave.speedway_to_frog:play_speedway_to_frog_save', 'Frog Speedway -> Frog Savestation (0xB106 -> 0xB167)'),
    ('norfair.frog_to_business', 'routes.kpdr.wave.frog_to_business:play_frog_save_to_business', 'Frog Savestation -> Business Center (0xB167 -> 0xA7DE)'),
    ('norfair.speedway_to_business', 'routes.kpdr.wave.frog_to_business:play_speedway_to_business', 'Frog Speedway -> Frog Savestation -> Business Center floor (0xB106 -> 0xA7DE)'),
    ('norfair.business_floor_to_ice_gate', 'routes.kpdr.ice.business_to_gate:play_business_to_ice_gate', 'Business Center (floor or elevator) -> Ice Beam Gate Room (0xA7DE -> 0xA815)'),
    ('norfair.business_floor_to_ice_gate_search', 'routes.kpdr.ice.business_to_gate:play_business_floor_to_ice_gate_search', 'Business Center floor -> Ice Beam Gate Room: beam search to the Super lip along the human line (460f vs 3,786f climb-and-drop)'),
    ('norfair.business_floor_to_ice_gate_v11', 'routes.kpdr.ice.business_to_gate:play_business_floor_to_ice_gate_v11', 'V11 Business Center floor -> Ice Beam Gate Room: beam to lip and spend exactly 1 Super on the green door', False),
    ('norfair.ice_gate_to_acid', 'routes.kpdr.ice.gate_to_acid:play_ice_gate_to_acid', 'Ice Beam Gate Room -> Ice Beam Acid/Trippers Room (0xA815 -> 0xA75D)'),
    ('norfair.ice_acid_to_snake', 'routes.kpdr.ice.acid_to_snake:play_ice_acid_to_snake', 'Ice Beam Acid/Trippers Room -> Ice Beam Snake Room (0xA75D -> 0xA8B9)'),
    ('norfair.ice_snake_to_ice', 'routes.kpdr.ice.snake_to_ice:play_ice_snake_to_ice', 'Ice Beam Snake Room -> Ice Beam Room collect (0xA8B9 -> 0xA890)'),
    ('norfair.ice_snake_to_ice_fast', 'routes.kpdr.ice.fast_route:play_ice_snake_to_ice_fast', 'Ice Snake -> Ice Beam collect via TAS-style right-column jumps and mid-air tunnel morph (0xA8B9 -> 0xA890)', False),
    ('norfair.ice_to_snake', 'routes.kpdr.ice.ice_to_snake:play_ice_to_snake', 'Ice Beam Room -> Ice Beam Snake Room return (0xA890 -> 0xA8B9)'),
    ('norfair.ice_return_mockball', 'routes.kpdr.ice.fast_route:play_ice_return_mockball', 'Ice Room -> Snake right shaft -> Acid -> Ice Gate mockball -> Business Center (0xA890 -> 0xA7DE, skips Tutorial)', False),
    ('norfair.golden_torizo_clean', 'combat.golden_torizo:play_golden_torizo_clean_room', 'Golden Torizo (0xB283 -> 0xB6C1) restore-free Charged Plasma fight, Super drop sweep, and Screw Attack Room exit'),
    ('norfair.metal_pirates_clean', 'combat.metal_pirates:play_metal_pirates_clean_room', 'Metal Pirates (0xB62B -> 0xB482) restore-free timed Charged Plasma kills, drop sweep, and gated alcove door exit'),
    ('norfair.ridley_autopilot', 'combat.ridley:play_ridley_autopilot', 'Ridley (0xB32E -> 0xB698) restore-free dispatcher: fingerprint-guarded benchmark fast path, reactive fight, death-grab/drop sweep, lava-safe left exit'),
    ('norfair.ridley_autopilot_reactive', 'combat.ridley:play_ridley_autopilot_reactive', 'Ridley autopilot with the benchmark fast path disabled (coverage / A-B mode)'),
    ('norfair.ridley_tank_roundtrip', 'routes.kpdr.norfair.ridley_return:play_ridley_tank_roundtrip', 'Ridley Tank Room (0xB698 -> 0xB32E): reactive E-Tank pickup (max_E=499) and east exit'),
    ('norfair.ridley_room_return', 'routes.kpdr.norfair.ridley_return:play_ridley_room_return', "Ridley's Room return (0xB32E -> 0xB37A): Space Jump climb to top-east door"),
    ('norfair.ln_farming_return', 'routes.kpdr.norfair.ridley_return:play_ln_farming_return', 'Lower Norfair Farming Room return (0xB37A -> 0xB482): Screw Attack dash-hop east'),
    ('norfair.plowerhouse_return', 'routes.kpdr.norfair.ridley_return:play_plowerhouse_return', 'Plowerhouse Room return (0xB482 -> 0xB62B): platform sprint and spin-hop across lava'),
    ('norfair.metal_pirates_return', 'routes.kpdr.norfair.ridley_return:play_metal_pirates_return', 'Metal Pirates Room return (0xB62B -> 0xB5D5): floor sprint hopping both pirates'),
    ('norfair.wasteland_return', 'routes.kpdr.norfair.ridley_return:play_wasteland_return', 'Wasteland return (0xB5D5 -> 0xB585): Space Jump shaft, 1 PB ceiling, morph bomb tunnel, ceiling door'),
    ('norfair.red_kihunter_return', 'routes.kpdr.norfair.ridley_return:play_red_kihunter_return', 'Red Kihunter Shaft return (0xB585 -> 0xB6EE): morph bomb tunnel and Screw/Space Jump climb'),
    ('norfair.fireflea_return', 'routes.kpdr.norfair.ridley_return:play_fireflea_return', 'Lower Norfair Fireflea Room return (0xB6EE -> 0xB510): Space Jump shaft climb to top-west door'),
    ('norfair.spring_ball_maze_return', 'routes.kpdr.norfair.ridley_return:play_spring_ball_maze_return', 'Spring Ball Maze return (0xB510 -> 0xB656): shaft climb + +5M pickup (max_M=25) + west exit'),
    ('norfair.spring_ball_maze_direct', 'routes.kpdr.norfair.ridley_return:play_spring_ball_maze_direct', 'Spring Ball Maze return (0xB510 -> 0xB656) direct without +5M pickup (alt)'),
    ('norfair.three_musketeers_return', 'routes.kpdr.norfair.ridley_return:play_three_musketeers_return', "Three Musketeers' Room return (0xB656 -> 0xAD5E): east slalom, r44 morph tunnel, 3 chimneys, west exit"),
    ('norfair.single_chamber_return', 'routes.kpdr.norfair.ridley_return:play_single_chamber_return', 'Single Chamber return (0xAD5E -> 0xACB3): crumble drop, c61/c48 bombs, r08 morph tunnel -> Bubble'),
    ('norfair.speed_hall_to_speed_room', 'routes.kpdr.norfair.to_speed:play_speed_hall_to_speed_room', 'Speed Booster Hall crumble dash + RAM-verified 1-Super door (0xACF0 -> 0xAD1B, M=0 safe)'),
    ('norfair.bubble_direct_to_farm', 'routes.kpdr.norfair.business_frog:play_bubble_direct_to_farm', 'Bubble Mountain direct (0xACB3 -> 0xAF72): 1-PB bottom-west exit skipping Purple Shaft detour'),
    ('norfair.un_farm_to_frog_speedway', 'routes.kpdr.norfair.business_frog:play_un_farm_to_frog_speedway', 'Upper Norfair Farming Room return (0xAF72 -> 0xB106): west sprint hopping central pit'),
    ('norfair.frog_speedway_return', 'routes.kpdr.norfair.business_frog:play_frog_speedway_return', 'Frog Speedway return (0xB106 -> 0xB167): full Speed Booster west sprint'),
    ('norfair.frog_save_return', 'routes.kpdr.norfair.business_frog:play_frog_save_return', 'Frog Savestation return (0xB167 -> 0xA7DE): west sprint into Business Center'),
    ('norfair.business_center_to_warehouse', 'routes.kpdr.norfair.business_frog:play_business_center_to_warehouse', 'Business Center return (0xA7DE -> 0xA6A1): Space Jump shaft climb and Warehouse elevator UP'),
    ('red_tower.warehouse_return', 'routes.kpdr.red_tower.red_stack:play_warehouse_return_to_boyon', 'Warehouse Entrance return (0xA6A1 -> 0xCF80): elevator settle and west sprint'),
    ('red_tower.boyon_return', 'routes.kpdr.red_tower.red_stack:play_boyon_return_to_tube', 'Boyon Gate Hall lower return (0xCF80 -> 0xCEFB): west sprint'),
    ('red_tower.maridia_tube_return', 'routes.kpdr.red_tower.red_stack:play_maridia_tube_return', 'Maridia Tube return (0xCEFB -> 0xCF54): west sprint hopping broken glass shaft'),
    ('red_tower.west_tube_return', 'routes.kpdr.red_tower.red_stack:play_west_tube_return', 'West Maridia Tube Tunnel return (0xCF54 -> 0xA408): west sprint'),
    ('red_tower.below_spazer_return', 'routes.kpdr.red_tower.red_stack:play_below_spazer_return', 'Below Spazer return (0xA408 -> 0xA3DD): west sprint hopping floor gaps'),
    ('red_tower.skree_boost_return', 'routes.kpdr.red_tower.red_stack:play_skree_boost_return', 'Skree Boost Room return (0xA3DD -> 0xA253): west sprint across pits into Red Tower'),
    ('red_tower.direct_to_hellway', 'routes.kpdr.red_tower.red_stack:play_red_tower_direct_to_hellway', 'Red Tower direct climb (0xA253 -> 0xA2F7): bottom-to-top Space Jump skipping Skree loop (0 Supers)'),
    ('red_tower.hellway_direct', 'routes.kpdr.red_tower.red_stack:play_hellway_direct', 'Hellway direct (0xA2F7 -> 0xA322): Screw Attack Space Jump east crossing'),
    ('red_tower.caterpillar_to_elevator', 'routes.kpdr.red_tower.red_stack:play_caterpillar_to_elevator', 'Caterpillar Room return (0xA322 -> 0x962A): Space Jump climb and Red Brinstar elevator UP'),
    ('red_tower.red_elevator_to_crateria', 'routes.kpdr.red_tower.red_stack:play_red_elevator_to_crateria', 'Red Brinstar Elevator Room (0x962A -> 0x948C): elevator settle, ceiling cap shot, climb out'),
    ('tourian.crateria_kihunter_return', 'routes.kpdr.tourian.entry:play_crateria_kihunter_return', 'Crateria Kihunter Room return (0x948C -> 0x95D4): shaft Space Jump, ceiling shot, west sprint'),
    ('tourian.crateria_tube_return', 'routes.kpdr.tourian.entry:play_crateria_tube_return', 'Crateria Tube return (0x95D4 -> 0x91F8): west sprint to Landing Site'),
    ('tourian.landing_site_gunship_refill', 'routes.kpdr.tourian.entry:play_landing_site_gunship_refill', 'Landing Site (0x91F8 -> 0x92FD): Speed Booster approach, Gunship full refill (499E/25M/10S/5PB), west sprint'),
    ('tourian.landing_site_direct', 'routes.kpdr.tourian.entry:play_landing_site_direct', 'Landing Site direct (0x91F8 -> 0x92FD): Speed Booster west sprint skipping Gunship (alt)'),
    ('tourian.parlor_to_terminator', 'routes.kpdr.tourian.entry:play_parlor_to_terminator', 'Parlor and Alcatraz (0x92FD -> 0x990D): upper hall crossing and c15 bomb wall to Terminator'),
    ('tourian.terminator_to_green_pirates', 'routes.kpdr.tourian.entry:play_terminator_to_green_pirates', 'Terminator Room (0x990D -> 0x99BD): Speed Booster down-ramp sprint to Green Pirates'),
    ('tourian.green_pirates_fast', 'routes.kpdr.tourian.entry:play_green_pirates_fast', 'Green Pirates Shaft (0x99BD -> 0xA5ED): fast inner-edge zigzag + pre-selected 1-Super red door'),
    ('tourian.statues_hallway_sprint', 'routes.kpdr.tourian.entry:play_statues_hallway_sprint', 'Statues Hallway (0xA5ED -> 0xA66A): Speed Booster east sprint and east-sill vault'),
    ('tourian.statues_room_to_tourian', 'routes.kpdr.tourian.entry:play_statues_room_to_tourian', 'Golden Four Statues Room (0xA66A -> 0xDAAE): reactive unlock, r21 bar clear, and Tourian elevator descent'),
    ('tourian.green_pirates_to_statues', 'routes.kpdr.tourian.entry:play_green_pirates_to_statues', 'Green Pirates Shaft (0x99BD -> 0xA5ED) direct moonwalk-safe descent and 1-Super red door to Statues Hallway'),
    ('tourian.first_room_direct', 'routes.kpdr.tourian.entry:play_tourian_first_room_direct', 'Tourian First Room elevator -> Metroid Room 1 direct (skips Upper Tourian Save Room)'),
    ('tourian.metroid_room_1', 'routes.kpdr.tourian.metroid_rooms:play_metroid_room_1', 'Metroid Room 1 (0xDAE1 -> 0xDB31) restore-free freeze+blast Skill'),
    ('tourian.metroid_room_2', 'routes.kpdr.tourian.metroid_rooms:play_metroid_room_2', 'Metroid Room 2 (0xDB31 -> 0xDB7D) restore-free freeze+blast Skill'),
    ('tourian.metroid_room_3', 'routes.kpdr.tourian.metroid_rooms:play_metroid_room_3', 'Metroid Room 3 (0xDB7D -> 0xDBCD) restore-free freeze+blast Skill'),
    ('tourian.metroid_room_4', 'routes.kpdr.tourian.metroid_rooms:play_metroid_room_4', 'Metroid Room 4 (0xDBCD -> 0xDC19) restore-free freeze+blast Skill'),
    ('tourian.metroid_rooms_all', 'routes.kpdr.tourian.metroid_rooms:play_metroid_rooms_all', 'Metroid Rooms 1-4 (rows 316-319, 0xDAE1 -> 0xDC19) restore-free Skill'),
    ('tourian.big_boy_room', 'routes.kpdr.tourian.metroid_rooms:play_big_boy_room', 'Big Boy Room (rows 322-323, 0xDCB1 -> 0xDCFF) restore-free Skill (energy-independent)'),
    ('tourian.rinka_shaft_direct', 'routes.kpdr.tourian.metroid_rooms:play_rinka_shaft_direct', 'Rinka Shaft direct drop -> Mother Brain (rows 328-330, skips Lower Tourian Save Room)'),
    ('tourian.mother_brain_phase12', 'combat.mother_brain:play_mother_brain_phase12', 'Mother Brain (0xDD58) reactive Ice Zebetite Skip, r09 tunnels, Glass/MB1, and zero-restore MB2 -> Rainbow Kneel'),
    ('tourian.mother_brain_phase12_v8', 'combat.mother_brain:play_mother_brain_phase12_v8_entry', 'Mother Brain phase 1 & 2 after the searched V8 post-G4 entry delay (arrival-RNG specific)'),
    ('tourian.mother_brain_phase12_v8_fast', 'combat.mother_brain:play_mother_brain_phase12_v8_fast_entry', 'Mother Brain phase 1 & 2, delay searched for the fast V8 Metroid-room line (arrival-RNG specific)'),
    ('tourian.metroid_rooms_v8', 'routes.kpdr.tourian.metroid_rooms:play_metroid_rooms_v8_entry', 'Metroid Rooms 1-4 (rows 316-319) after the searched V8 arrival delay (arrival-RNG specific)'),
    ('kraid.varia_to_kraid', 'routes.kpdr.kraid.varia_return:play_varia_to_kraid', 'Varia Suit Room -> Kraid Room return'),
    ('red_tower.first_ascent', 'routes.kpdr.red_tower.red_stack:play_first_red_ascent', 'Sloaters refill, right-wall kick onto the first frozen Ripper, and climb to Hellway'),
    ('red_tower.ascent_searched', 'routes.kpdr.red_tower.beam_climb:play_red_ascent_searched', 'Sloaters refill, then searched no-miss climbing legs to Hellway'),
    ('red_tower.upper_space_jump', 'routes.kpdr.red_tower.red_stack:play_red_upper_space_jump', 'Red Tower upper shaft Space Jumps, ceiling shot and Hellway exit'),
    ('red_tower.hellway_to_skree_maridia', 'routes.kpdr.red_tower.red_stack:play_red_tower_hellway_to_skree_maridia', 'Red Tower Hellway descent (0xA253 -> 0xA3DD): Geega PB/HP farm, Wave floor clear (0 PB), Sloaters HP fallback'),
    ('red_tower.below_spazer_east_search', 'routes.kpdr.red_tower.below_spazer_west:play_below_spazer_east_search', 'Below Spazer (0xA408 -> 0xCF54) east crossing via beam search (r162)', False),
    ('wrecked_ship.moat', 'routes.kpdr.wrecked_ship.moat:play_moat_cross', 'Moat shinespark crossing'),
    ('wrecked_ship.west_ocean', 'routes.kpdr.wrecked_ship.west_ocean:play_west_ocean_over_ocean_spark', 'West Ocean over-ocean spark to Wrecked Ship'),
    ('wrecked_ship.west_ocean_late_spark', 'routes.kpdr.wrecked_ship.west_ocean:play_west_ocean_late_spark', 'West Ocean spin-carry late shinespark into Wrecked Ship Entrance (105 HP cost, saves 31 HP)'),
    ('wrecked_ship.phantoon_clean', 'routes.kpdr.wrecked_ship.phantoon_fight:play_phantoon_clean_fight_and_exit', 'Phantoon Clean reactive right-wall sniper + drop harvest + loot exit (0xCD13 -> 0xCC6F)'),
    ('wrecked_ship.phantoon_search', 'routes.kpdr.wrecked_ship.phantoon_fight:play_phantoon_search_fight_and_exit', 'Phantoon lookahead fight planned in worker emulators from the live entry + loot exit (0xCD13 -> 0xCC6F)', False),
    ('wrecked_ship.attic_beam_harvest', 'routes.kpdr.wrecked_ship.gravity_collect:play_attic_beam_harvest', 'Attic beam-only kill-all + drop harvest + running exit to West Ocean (keeps the Power Bomb)'),
    ('maridia.tube_direct', 'routes.kpdr.maridia.entry:play_tube_direct', 'Maridia Tube break (0xCEFB -> 0xCFC9): momentum-safe PB select, break glass, climb to Main Street'),
    ('maridia.everest_short_sparks', 'routes.kpdr.maridia.entry:play_everest_short_sparks', 'Mt. Everest (0xD0B9 -> 0xD1A3): two vertical short-charge shinesparks to Crab Shaft'),
    ('maridia.crab_shaft_direct', 'routes.kpdr.maridia.entry:play_crab_shaft_direct', 'Crab Shaft (0xD1A3 -> 0xD5A7): beam floor clear and 1-Super green door to Aqueduct'),
    ('maridia.aqueduct_short_spark', 'routes.kpdr.maridia.entry:play_aqueduct_short_spark', 'Aqueduct (0xD5A7 -> 0xD617): 1-PB floor clear and vertical short spark to Botwoon Hallway'),
    ('maridia.botwoon_hallway_direct', 'routes.kpdr.maridia.entry:play_botwoon_hallway_direct', 'Botwoon Hallway (0xD617 -> 0xD95E): c36 shot-block verified short-charge to Botwoon'),
    ('maridia.draygon_clean', 'routes.kpdr.maridia.post_draygon:play_draygon_clean_room', 'Draygon Clean reactive shinespark quick kill + Charge fallback + Space Jump Room entry (0xDA60 -> 0xD9AA)'),
    ('maridia.space_jump_pickup', 'routes.kpdr.maridia.post_draygon:play_space_jump_pickup', 'Space Jump Room entry to pedestal item pickup and fanfare settle (0xD9AA)'),
    ('maridia.space_jump_room_exit', 'routes.kpdr.maridia.post_draygon:play_space_jump_room_exit', 'Space Jump pedestal to the settled Draygon Room entry'),
    ('maridia.draygon_room_exit', 'routes.kpdr.maridia.post_draygon:play_draygon_room_exit', 'Draygon arena runway and Space Jumps to The Precious Room'),
    ('maridia.precious_space_jump', 'routes.kpdr.maridia.post_draygon:play_precious_space_jump', 'The Precious Room shaft climb to Colosseum'),
    ('maridia.halfie_return_drop', 'routes.kpdr.maridia.post_draygon:play_halfie_return_drop', 'Halfie Climb direct drop to East Cactus Alley'),
    ('maridia.west_cactus_drop', 'routes.kpdr.maridia.post_draygon:play_west_cactus_drop', 'West Cactus Alley direct drop to Butterfly Room'),
    ('maridia.colosseum_recharge', 'routes.kpdr.maridia.post_draygon:play_colosseum_recharge', 'Colosseum five-Missile red hatch, Energy Recharge and carried-speed Space Jump to Halfie Climb'),
    ('maridia.east_cactus_direct', 'routes.kpdr.maridia.post_draygon:play_east_cactus_direct', 'East Cactus Alley top corridor, floor passage, morph slot and west shaft'),
    ('maridia.plasma_spark_ascent', 'routes.kpdr.maridia.post_draygon:play_plasma_spark_ascent', 'Plasma Spark Room Space Jump from the Butterfly hatch to Kassiuz'),
    ('maridia.kassiuz_climb', 'routes.kpdr.maridia.post_draygon:play_kassiuz_climb', 'Kassiuz Room Space Jump climb to the Plasma Tutorial hatch'),
    ('maridia.plasma_pickup', 'routes.kpdr.maridia.post_draygon:play_plasma_pickup', 'Plasma Room descent, orb, pickup and fanfare until control returns'),
    ('maridia.plasma_room_exit', 'routes.kpdr.maridia.post_draygon:play_plasma_room_exit', 'Plasma Room pirates and Tutorial hatch without spending ammo'),
    ('maridia.plasma_spark_return', 'routes.kpdr.maridia.post_draygon:play_plasma_spark_return', 'Plasma Spark west shaft descent and one-Super Toilet Bowl hatch'),
    ('maridia.crab_tunnel_turnback', 'routes.kpdr.maridia.post_draygon:play_crab_tunnel_turnback', 'Crab Tunnel turnback through the entry hatch to Crab Hole'),
    ('maridia.boyon_gate_with_super', 'routes.kpdr.maridia.post_draygon:play_boyon_gate_with_super', 'East Tunnel one-Super gate shot and Warehouse Entrance drop'),
    ('maridia.plasma_tutorial_return', 'routes.kpdr.maridia.plasma_return:play_plasma_tutorial_return', 'Plasma Tutorial return (0xD27E -> 0xD387): Puyo sweep with live 0xF345 S/PB drop collection'),
    ('maridia.kassiuz_return', 'routes.kpdr.maridia.plasma_return:play_kassiuz_return', 'Kassiuz Room return (0xD387 -> 0xD340): fast drop when S>=1, else en-route Hiru harvest'),
    ('maridia.plasma_spark_return_reliable', 'routes.kpdr.maridia.plasma_return:play_plasma_spark_return_reliable', 'Plasma Spark return (0xD340 -> 0xD408): zero-overhead when S>=1, en-route s8/s7 Hiru + bounded Kassiuz bounce when S==0'),
    ('maridia.toilet_bowl_drop', 'routes.kpdr.maridia.plasma_return:play_toilet_bowl_drop', 'Toilet Bowl vertical drop (0xD408 -> 0xD48E)'),
    ('maridia.oasis_to_west_sand', 'routes.kpdr.maridia.plasma_return:play_oasis_to_west_sand', 'Oasis chute drop, r21 bomb clear, and west exit to West Sand Hall (0xD48E -> 0xD461)'),
    ('maridia.west_sand_direct', 'routes.kpdr.maridia.plasma_return:play_west_sand_direct', 'West Sand Hall Space Jump glide west over quicksand (0xD461 -> 0xD252, retires static override)'),
    ('maridia.lonely_crab_direct', 'routes.kpdr.maridia.plasma_return:play_lonely_crab_direct', 'Lonely Crab Room west sprint with conditional ceiling Sciser PB top-off (0xD252 -> 0xD21C)'),
    ('maridia.crab_hole_direct', 'routes.kpdr.maridia.plasma_return:play_crab_hole_direct', 'Crab Hole direct morph chute to Boyon Gate (r232-234 collapsed, 0xD21C -> 0xCF80, skips Crab Tunnel)'),
    ('maridia.boyon_gate_reliable', 'routes.kpdr.maridia.plasma_return:play_boyon_gate_reliable', 'Boyon Gate Hall (0xCF80 -> 0xA6A1): zero-overhead when S>=1 with bounded Zebbo S==0 fallback'),
    ('norfair.warehouse_down_to_business', 'routes.kpdr.norfair.lower_norfair_approach:play_warehouse_down_to_business', 'Warehouse Entrance elevator DOWN to Business Center (0xA6A1 -> 0xA7DE)'),
    ('norfair.frog_save_east', 'routes.kpdr.norfair.lower_norfair_approach:play_frog_save_east', 'Frog Savestation east crossing into Frog Speedway (0xB167 -> 0xB106)'),
    ('norfair.frog_speedway_east', 'routes.kpdr.norfair.lower_norfair_approach:play_frog_speedway_east', 'Frog Speedway east Speed Booster sprint to UN Farm (0xB106 -> 0xAF72)'),
    ('norfair.un_farm_east', 'routes.kpdr.norfair.lower_norfair_approach:play_un_farm_east', 'Upper Norfair Farming Room east crossing to Bubble Mountain (0xAF72 -> 0xACB3)'),
    ('norfair.bubble_bottom_drop', 'routes.kpdr.norfair.lower_norfair_approach:play_bubble_bottom_drop', 'Bubble Mountain bottom-west floor shot and drop into Purple Shaft (0xACB3 -> 0xAEDF)'),
    ('norfair.purple_shaft_return', 'routes.kpdr.norfair.lower_norfair_approach:play_purple_shaft_return', 'Purple Shaft direct drop (0xAEDF -> 0xAEB4) with bounded Gamet refill only if E<210 or PB<4'),
    ('norfair.magdollite_direct', 'routes.kpdr.norfair.lower_norfair_approach:play_magdollite_direct', 'Magdollite Tunnel Space Jump glide east (0xAEB4 -> 0xAE74)'),
    ('norfair.kronic_boost_direct', 'routes.kpdr.norfair.lower_norfair_approach:play_kronic_boost_direct', 'Kronic Boost Room east shaft drop and 1-PB yellow door to Lava Dive (0xAE74 -> 0xAF14)'),
    ('norfair.lava_dive_direct', 'routes.kpdr.norfair.lower_norfair_approach:play_lava_dive_direct', 'Lava Dive Room under-rock descent and spike-free climb to LN Elevator (0xAF14 -> 0xAF3F)'),
    ('norfair.ln_elevator_down', 'routes.kpdr.norfair.lower_norfair_approach:play_ln_elevator_down', 'Lower Norfair Elevator DOWN to Main Hall (0xAF3F -> 0xB236)'),
    ('norfair.main_hall_west', 'routes.kpdr.norfair.lower_norfair_approach:play_main_hall_west', 'Lower Norfair Main Hall elevator settle and Space Jump glide west to Acid Statue (0xB236 -> 0xB1E5)'),
    ('norfair.acid_statue_1pb', 'routes.kpdr.norfair.lower_norfair_approach:play_acid_statue_1pb', 'Acid Statue Room (0xB1E5 -> 0xB283): 1 mandatory PB for Chozo + normal bombs at r40..41 (saves 1 PB)'),
    ('norfair.screw_attack_pickup_and_exit', 'routes.kpdr.norfair.lower_norfair_approach:play_screw_attack_pickup_and_exit', 'Screw Attack pickup + fanfare + west exit to Golden Torizo (r252-253 collapsed, 0xB6C1 -> 0xB283)'),
    ('norfair.gt_supers_pickup', 'routes.kpdr.norfair.lower_norfair_approach:play_gt_supers_pickup', 'Golden Torizo ceiling Super expansion pickup (maxS=10) and east exit (0xB283 -> 0xB6C1)'),
    ('norfair.screw_attack_to_recharge', 'routes.kpdr.norfair.lower_norfair_approach:play_screw_attack_to_recharge', 'Screw Attack Room climb to middle-east GT Energy Recharge door (0xB6C1 -> 0xB305)'),
    ('norfair.gt_recharge_roundtrip', 'routes.kpdr.norfair.lower_norfair_approach:play_gt_recharge_roundtrip', 'GT Energy Recharge full health refill and west exit (0xB305 -> 0xB6C1)'),
    ('norfair.screw_attack_to_fast_ripper', 'routes.kpdr.norfair.lower_norfair_approach:play_screw_attack_to_fast_ripper', 'Screw Attack Room upper climb to top-east Fast Ripper door (0xB6C1 -> 0xB2DA)'),
    ('norfair.fast_ripper_direct', 'routes.kpdr.norfair.lower_norfair_gauntlet:play_fast_ripper_direct', 'Fast Ripper Room Screw Attack glide east and c52 gate open (0xB2DA -> 0xB3A5)'),
    ('norfair.fast_pillars_direct', 'routes.kpdr.norfair.lower_norfair_gauntlet:play_fast_pillars_direct', 'Fast Pillars Setup Room flat bottom sprint east (0xB3A5 -> 0xB457)'),
    ('norfair.pillar_room_direct', 'routes.kpdr.norfair.lower_norfair_gauntlet:play_pillar_room_direct', 'Lower Norfair Pillar Room Screw Attack glide east above r9 bases (0xB457 -> 0xB4AD)'),
    ('norfair.worst_room_direct', 'routes.kpdr.norfair.lower_norfair_gauntlet:play_worst_room_direct', 'Worst Room in the Game Screw Attack Space Jump climb to east door (0xB4AD -> 0xB4E5)'),
    ('norfair.amphitheatre_direct', 'routes.kpdr.norfair.lower_norfair_gauntlet:play_amphitheatre_direct', 'Amphitheatre direct under-wall drop and c31..33 chimney climb (0xB4E5 -> 0xB585)'),
    ('norfair.red_kihunter_direct', 'routes.kpdr.norfair.lower_norfair_gauntlet:play_red_kihunter_direct', 'Red Kihunter Shaft direct descent + morph bombs + 1-PB yellow hatch (r263-265 collapsed, 0xB585 -> 0xB5D5)'),
    ('norfair.wasteland_direct', 'routes.kpdr.norfair.lower_norfair_gauntlet:play_wasteland_direct', 'Wasteland direct r9 morph tunnel, 1-PB floor, spike shaft + alcove, 1-Super green door (0xB5D5 -> 0xB62B)'),
    ('norfair.metal_pirates_from_door', 'routes.kpdr.norfair.lower_norfair_gauntlet:play_metal_pirates_from_door', 'Metal Pirates entry ledge drop + metal_pirates_clean (r267-268 collapsed, 0xB62B -> 0xB482)'),
    ('norfair.plowerhouse_west', 'routes.kpdr.norfair.lower_norfair_gauntlet:play_plowerhouse_west', 'Plowerhouse Room west platform dash-hop over lava (0xB482 -> 0xB37A)'),
    ('norfair.ln_farming_to_ridley', 'routes.kpdr.norfair.lower_norfair_gauntlet:play_ln_farming_to_ridley', 'Lower Norfair Farming Room west glide, 1-Super green eye door kill, settled Ridley entrance (0xB37A -> 0xB32E)'),
    ('maridia.botwoon_clean', 'routes.kpdr.maridia.entry:play_botwoon_clean_room', 'Botwoon Clean reactive right-wall sniper + drop harvest + east exit (0xD95E -> 0xD7E4)'),
    ('maridia.full_halfie', 'routes.kpdr.maridia.halfie_climb:play_full_halfie_chain', 'Botwoon E-Tank -> Halfie Climb -> Colosseum Full Halfie Shinespark (rows 206-208, 0xD7E4 -> 0xD78F)'),
    ('maridia.halfie_climb_wj', 'routes.kpdr.maridia.halfie_climb:play_halfie_climb_walljump', 'Halfie Climb Room (0xD913 -> 0xD72A) grappleless 5-kick single-wall-jump climb'),
    ('maridia.precious_direct', 'routes.kpdr.maridia.halfie_climb:play_precious_room_direct', 'The Precious Room (0xD78F -> 0xDA60) grappleless direct drop to Draygon'),
    ('escape.mb3_closeout', 'combat.mother_brain:play_mother_brain_closeout', 'Mother Brain 3 Hyper Beam closeout -> Escape Room 1'),
    ('escape.climb', 'combat.escape:play_escape_climb', 'Crateria Climb escape ascent (dash+walk entry tuning)'),
    ('escape.climb_spark', 'combat.escape:play_escape_climb_spark', 'Escape Climb short-charge vertical shinespark with Space Jump fallback'),
    ('escape.mb3_close', 'combat.mother_brain:play_mother_brain_closeout_close', 'Mother Brain 3 close-range lookahead Hyper kill -> Escape Room 1'),
    ('escape.room3_search', 'combat.escape:play_tourian_escape_three_search', 'Tourian Escape Room 3 live beam-search route'),
    ('escape.room4_search', 'combat.escape:play_tourian_escape_four_search', 'Tourian Escape Room 4 live beam-search route'),
    ('escape.room1_tas', 'combat.escape:play_tourian_escape_one_tas', 'Tourian Escape Room 1 following the 100% TAS from the live entry', False),
    ('escape.room2_tas', 'combat.escape:play_tourian_escape_two_tas', 'Tourian Escape Room 2 following the 100% TAS from the live entry', False),
    ('escape.room3_tas', 'combat.escape:play_tourian_escape_three_tas', 'Tourian Escape Room 3 following the 100% TAS from the live entry', False),
    ('escape.room4_tas', 'combat.escape:play_tourian_escape_four_tas', 'Tourian Escape Room 4 following the 100% TAS from the live entry', False),
    ('escape.room3_spark', 'combat.escape:play_tourian_escape_three_spark', 'Tourian Escape Room 3 without Space Jump: blue floor run and vertical shinespark'),
    ('escape.room4_nosj', 'combat.escape:play_tourian_escape_four_nosj', 'Tourian Escape Room 4 without Space Jump: wall-kick beam legs and a steered shaft fall', False),
    ('escape.parlor_beam', 'combat.escape:play_escape_parlor_beam', 'Escape Parlor in three chord-beam legs, ranked by Landing Site arrival', False),
    ('escape.parlor_search', 'combat.escape:play_escape_parlor_search', 'Escape Parlor live beam-search route'),
    ('norfair.ice_snake_to_tutorial_search', 'routes.kpdr.ice.snake_to_tutorial:play_ice_snake_to_tutorial_search', 'Ice Beam Snake Room (0xA8B9 -> 0xA865) live beam-search return to Tutorial', False),
    ('norfair.ice_tutorial_to_gate_search', 'routes.kpdr.ice.tutorial_to_gate:play_ice_tutorial_to_gate_search', 'Ice Beam Tutorial Room (0xA865 -> 0xA815) live beam-search return to Gate', False),
    ('norfair.ice_gate_to_business', 'routes.kpdr.ice.gate_to_business:play_ice_gate_to_business', 'Ice Beam Gate Room (0xA815 -> 0xA7DE) return to Business Center'),
    ('norfair.business_super_to_warehouse_search', 'routes.kpdr.norfair.business_climb:play_business_super_to_warehouse_search', 'Business Center Super lip (0xA7DE -> 0xA6A1) live beam-search to elevator and ride UP', False),
    ('wrecked_ship.alpha_pb_to_caterpillar_search', 'routes.kpdr.wrecked_ship.alpha_pb_escape:play_alpha_pb_to_caterpillar_search', 'Alpha Power Bomb Room (0xA3AE -> 0xA322) live beam-search east return to Caterpillar', False),
    ('wrecked_ship.ws_basement_to_main', 'routes.kpdr.wrecked_ship:play_ws_basement_to_main', 'Powered Wrecked Ship Basement (0xCC6F -> 0xCAF6) return to Main Shaft (r141)'),
    ('wrecked_ship.ws_main_to_attic_search', 'routes.kpdr.wrecked_ship.ws_main_climb:play_ws_main_to_attic_search', 'Powered Wrecked Ship Main Shaft (0xCAF6 -> 0xCA52) live beam-search climb to Attic (r142)', False),
    ('wrecked_ship.west_ocean_to_pancakes_search', 'routes.kpdr.wrecked_ship.gravity_collect:play_west_ocean_to_pancakes_search', 'West Ocean (0x93FE -> 0x9461) live beam-search + col-21 bomb tunnel to Pancakes (r144)', False),
    ('red_tower.hellway_east_search', 'routes.rooms.hellway:play_hellway_east', 'Hellway (0xA2F7 -> 0xA322) route-agnostic 2-dboost live beam-search east crossing', False),
    ('red_tower.hellway_to_red_tower_search', 'routes.rooms.hellway:play_hellway_west', 'Hellway (0xA2F7 -> 0xA253) route-agnostic 2-dboost live beam-search west return to Red Tower', False),
    ('norfair.ridley_lookahead', 'routes.kpdr.norfair.lower_norfair_gauntlet:play_ridley_lookahead', 'Ridley (0xB32E -> 0xB698) 40f lookahead Charged Plasma kill, drop sweep, and left exit (r271)', False),
    ('tourian.mother_brain_phase12_search', 'routes.kpdr.tourian.metroid_rooms:play_mother_brain_phase12_search', 'Mother Brain Phase 1 & 2 (0xDD58 -> pose 233) with bounded entry-delay lookahead (r331)', False),
)


def _build_skill_registry(specs: Sequence[tuple[Any, ...]]) -> dict[str, SkillEntry]:
    registry: dict[str, SkillEntry] = {}
    for spec in specs:
        skill_id, target, description = spec[0], spec[1], spec[2]
        restore_free = bool(spec[3]) if len(spec) > 3 else True
        mod_rel, func = target.split(":", 1)
        module = mod_rel if mod_rel.startswith("super_metroid.") else f"super_metroid.{mod_rel}"
        registry[skill_id] = SkillEntry(
            skill_id=skill_id, module=module, func=func, description=description, restore_free=restore_free,
        )
    return registry


SKILL_REGISTRY: dict[str, SkillEntry] = _build_skill_registry(_SKILL_SPECS)


def resolve_skill(target: str) -> tuple[Callable[[Any], Any], str]:
    """Resolve either a registered skill_id or ``module.path:func``."""
    if target in SKILL_REGISTRY:
        entry = SKILL_REGISTRY[target]
        return entry.load(), entry.skill_id
    if ":" in target:
        mod, fn = target.split(":", 1)
        return getattr(importlib.import_module(mod), fn), target
    raise KeyError(f"unknown skill {target!r}; available: {sorted(SKILL_REGISTRY)}")


def _parse_int_mask(value: Any) -> int:
    if value is None:
        return 0
    return int(value, 0) if isinstance(value, str) else int(value)


def _parse_range(value: Any) -> tuple[int, int] | None:
    if value is None:
        return None
    if len(value) != 2:
        raise ValueError(f"range must have 2 elements, got {value!r}")
    lo, hi = int(value[0]), int(value[1])
    if lo > hi:
        raise ValueError(f"range low {lo} exceeds high {hi}")
    return (lo, hi)


@dataclass(frozen=True)
class StateContract:
    """State-aware entry/exit contract checked against live RAM summaries."""

    room: str | None = None
    min_energy: int | None = None
    min_missiles: int | None = None
    min_max_missiles: int | None = None
    min_supers: int | None = None
    min_max_supers: int | None = None
    min_power_bombs: int | None = None
    items_mask: int = 0
    forbid_items_mask: int = 0
    beams_mask: int = 0
    forbid_beams_mask: int = 0
    x_range: tuple[int, int] | None = None
    y_range: tuple[int, int] | None = None
    require_settled: bool = True

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> StateContract:
        return cls(
            room=None if data.get("room") is None else str(data["room"]),
            min_energy=None if data.get("min_energy") is None else int(data["min_energy"]),
            min_missiles=None if data.get("min_missiles") is None else int(data["min_missiles"]),
            min_max_missiles=None if data.get("min_max_missiles") is None else int(data["min_max_missiles"]),
            min_supers=None if data.get("min_supers") is None else int(data["min_supers"]),
            min_max_supers=None if data.get("min_max_supers") is None else int(data["min_max_supers"]),
            min_power_bombs=None if data.get("min_power_bombs") is None else int(data["min_power_bombs"]),
            items_mask=_parse_int_mask(data.get("items_mask", 0)),
            forbid_items_mask=_parse_int_mask(data.get("forbid_items_mask", 0)),
            beams_mask=_parse_int_mask(data.get("beams_mask", 0)),
            forbid_beams_mask=_parse_int_mask(data.get("forbid_beams_mask", 0)),
            x_range=_parse_range(data.get("x_range")),
            y_range=_parse_range(data.get("y_range")),
            require_settled=bool(data.get("require_settled", True)),
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.room is not None:
            out["room"] = self.room
        for field_name in (
            "min_energy", "min_missiles", "min_max_missiles",
            "min_supers", "min_max_supers", "min_power_bombs",
        ):
            val = getattr(self, field_name)
            if val is not None:
                out[field_name] = val
        for mask_name in ("items_mask", "forbid_items_mask", "beams_mask", "forbid_beams_mask"):
            val = getattr(self, mask_name)
            if val:
                out[mask_name] = f"0x{val:04X}"
        if self.x_range is not None:
            out["x_range"] = list(self.x_range)
        if self.y_range is not None:
            out["y_range"] = list(self.y_range)
        if not self.require_settled:
            out["require_settled"] = False
        return out

    def check(self, summary: Mapping[str, Any]) -> list[str]:
        """Return list of human-readable contract violation messages (empty = pass)."""
        failures: list[str] = []
        if self.room is not None and _parse_int_mask(self.room) != _parse_int_mask(summary.get("room", 0)):
            failures.append(f"room {summary.get('room')} != expected {self.room}")
        if self.require_settled:
            gs = int(summary.get("game_state", 0))
            door = int(summary.get("door_transition", 0))
            energy = int(summary.get("energy", 0))
            if gs != 8 or door != 0 or energy <= 0:
                failures.append(f"unsettled/dead state (gs={gs}, door={door}, E={energy})")
        checks = (
            ("min_energy", "energy", "E"),
            ("min_missiles", "missiles", "M"),
            ("min_max_missiles", "max_missiles", "max_M"),
            ("min_supers", "supers", "S"),
            ("min_max_supers", "max_supers", "max_S"),
            ("min_power_bombs", "power_bombs", "PB"),
        )
        for attr, key, label in checks:
            req = getattr(self, attr)
            if req is not None:
                got = int(summary.get(key, 0))
                if got < req:
                    failures.append(f"{label}={got} < required {req}")
        items = _parse_int_mask(summary.get("items", 0))
        beams = _parse_int_mask(summary.get("beams", 0))
        if self.items_mask and (items & self.items_mask) != self.items_mask:
            failures.append(f"items 0x{items:04X} missing mask 0x{self.items_mask:04X}")
        if self.forbid_items_mask and (items & self.forbid_items_mask):
            failures.append(f"items 0x{items:04X} has forbidden mask 0x{self.forbid_items_mask:04X}")
        if self.beams_mask and (beams & self.beams_mask) != self.beams_mask:
            failures.append(f"beams 0x{beams:04X} missing mask 0x{self.beams_mask:04X}")
        if self.forbid_beams_mask and (beams & self.forbid_beams_mask):
            failures.append(f"beams 0x{beams:04X} has forbidden mask 0x{self.forbid_beams_mask:04X}")
        xy = summary.get("xy") or (0, 0)
        if self.x_range is not None and not (self.x_range[0] <= int(xy[0]) <= self.x_range[1]):
            failures.append(f"x={int(xy[0])} outside {list(self.x_range)}")
        if self.y_range is not None and not (self.y_range[0] <= int(xy[1]) <= self.y_range[1]):
            failures.append(f"y={int(xy[1])} outside {list(self.y_range)}")
        return failures


@dataclass(frozen=True)
class SegmentRule:
    """One swappable segment replacement rule over inclusive board rows."""

    rule_id: str
    start_row: int
    end_row: int
    from_room: str
    to_room: str | None
    mode: str = "tape"           # "tape" | "skill" | "override"
    target: str | None = None    # skill_id or relative .npz path
    enabled: bool = True
    follow_rows: int = 3         # downstream rows checked in local A/B
    name: str = ""
    notes: str = ""
    entry_contract: StateContract | None = None
    exit_contract: StateContract | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SegmentRule:
        mode = str(data.get("mode", "tape"))
        if mode not in ("tape", "skill", "override"):
            raise ValueError(f"invalid rule mode {mode!r} in {data.get('rule_id')!r}")
        entry_raw = data.get("entry_contract")
        exit_raw = data.get("exit_contract")
        return cls(
            rule_id=str(data["rule_id"]),
            start_row=int(data["start_row"]),
            end_row=int(data["end_row"]),
            from_room=str(data["from_room"]),
            to_room=None if data.get("to_room") is None else str(data["to_room"]),
            mode=mode,
            target=None if data.get("target") is None else str(data["target"]),
            enabled=bool(data.get("enabled", True)),
            follow_rows=int(data.get("follow_rows", 3)),
            name=str(data.get("name", data["rule_id"])),
            notes=str(data.get("notes", "")),
            entry_contract=None if entry_raw is None else StateContract.from_dict(entry_raw),
            exit_contract=None if exit_raw is None else StateContract.from_dict(exit_raw),
        )

    def to_dict(self) -> dict[str, Any]:
        out = {
            "rule_id": self.rule_id,
            "name": self.name,
            "start_row": self.start_row,
            "end_row": self.end_row,
            "from_room": self.from_room,
            "to_room": self.to_room,
            "mode": self.mode,
            "target": self.target,
            "enabled": self.enabled,
            "follow_rows": self.follow_rows,
            "notes": self.notes,
        }
        if self.entry_contract is not None:
            out["entry_contract"] = self.entry_contract.to_dict()
        if self.exit_contract is not None:
            out["exit_contract"] = self.exit_contract.to_dict()
        return out

    def is_active(self) -> bool:
        return self.enabled and self.mode != "tape"


@dataclass(frozen=True)
class RoutePolicy:
    """Named route policy combining baseline tape with swappable segment rules."""

    policy_id: str
    description: str
    route_variant: str = "early_ice"
    parent: str | None = None
    rules: tuple[SegmentRule, ...] = ()
    leg_plan: LegPlan | None = None

    def rule_by_id(self, rule_id: str) -> SegmentRule:
        for r in self.rules:
            if r.rule_id == rule_id:
                return r
        raise KeyError(f"rule {rule_id!r} not in policy {self.policy_id!r}")

    def active_rules(self) -> tuple[SegmentRule, ...]:
        active = tuple(sorted((r for r in self.rules if r.is_active()), key=lambda r: r.start_row))
        # Guard against overlapping active row ranges.
        for prev, nxt in zip(active, active[1:]):
            if prev.end_row >= nxt.start_row:
                raise ValueError(
                    f"overlapping active rules {prev.rule_id!r} ({prev.start_row}..{prev.end_row}) "
                    f"and {nxt.rule_id!r} ({nxt.start_row}..{nxt.end_row})"
                )
        return active

    def with_toggles(
        self,
        *,
        enable: Sequence[str] = (),
        disable: Sequence[str] = (),
        use_tape: Sequence[str] = (),
    ) -> RoutePolicy:
        """Return a new RoutePolicy with CLI toggles applied (instant swap/rollback)."""
        known = {r.rule_id for r in self.rules}
        for rid in (*enable, *disable, *use_tape):
            if rid not in known:
                raise KeyError(f"unknown rule {rid!r} in policy {self.policy_id!r}")
        en_set, dis_set, tape_set = set(enable), set(disable), set(use_tape)
        updated: list[SegmentRule] = []
        for r in self.rules:
            nr = r
            if r.rule_id in en_set:
                nr = replace(nr, enabled=True)
            if r.rule_id in dis_set:
                nr = replace(nr, enabled=False)
            if r.rule_id in tape_set:
                nr = replace(nr, mode="tape", enabled=False)
            updated.append(nr)
        return replace(self, rules=tuple(updated))

    def to_dict(self) -> dict[str, Any]:
        return {
            "policy_id": self.policy_id,
            "description": self.description,
            "route_variant": self.route_variant,
            "parent": self.parent,
            "rules": [r.to_dict() for r in self.rules],
            **({"leg_plan": self.leg_plan.to_dict()} if self.leg_plan is not None else {}),
        }


def list_policy_ids(profiles_dir: Path = PROFILES_DIR) -> list[str]:
    if not profiles_dir.is_dir():
        return []
    return sorted(p.stem for p in profiles_dir.glob("*.json"))


def load_policy(policy_ref: str | Path, *, profiles_dir: Path = PROFILES_DIR) -> RoutePolicy:
    """Load a RoutePolicy by ID or path, resolving single-parent inheritance."""
    path = Path(policy_ref)
    if not path.is_file():
        path = profiles_dir / f"{policy_ref}.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"route policy {policy_ref!r} not found (checked {path}); "
            f"available: {list_policy_ids(profiles_dir)}"
        )
    raw = json.loads(path.read_text())
    parent_id = raw.get("parent")
    leg_plan = LegPlan.from_dict(raw["leg_plan"]) if "leg_plan" in raw else None
    if leg_plan is not None and parent_id:
        raise ValueError("a leg plan has its own row numbering and cannot inherit rules")
    merged_rules: dict[str, SegmentRule] = {}
    if parent_id:
        parent = load_policy(parent_id, profiles_dir=profiles_dir)
        if parent.leg_plan is not None:
            raise ValueError("a leg plan cannot be inherited")
        for r in parent.rules:
            merged_rules[r.rule_id] = r
    for r_raw in raw.get("rules", ()):
        rule = SegmentRule.from_dict(r_raw)
        merged_rules[rule.rule_id] = rule
    ordered = tuple(sorted(merged_rules.values(), key=lambda r: (r.start_row, r.rule_id)))
    return RoutePolicy(
        policy_id=str(raw.get("policy_id", path.stem)),
        description=str(raw.get("description", "")),
        route_variant=str(raw.get("route_variant", "early_ice")),
        parent=parent_id,
        rules=ordered,
        leg_plan=leg_plan,
    )


def _profile_rule_index(search_dirs: Sequence[Path]) -> dict[str, list[tuple[Path, dict[str, Any]]]]:
    """Every rule dict in every route profile JSON under ``search_dirs``, by rule_id."""
    index: dict[str, list[tuple[Path, dict[str, Any]]]] = {}
    for base in search_dirs:
        for path in sorted(base.rglob("*.json")):
            if path.name.endswith(("_clean.json", "_ledger.json", "_splits.json")):
                continue
            try:
                raw = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if not (isinstance(raw, dict) and "policy_id" in raw and isinstance(raw.get("rules"), list)):
                continue
            for rule in raw["rules"]:
                if isinstance(rule, dict) and "rule_id" in rule:
                    index.setdefault(str(rule["rule_id"]), []).append((path, rule))
    return index


def flatten_lineage(
    stem: Path,
    *,
    from_row: int = 0,
    search_dirs: Sequence[Path] = (PROFILES_DIR, GAME_DIR / "recordings"),
) -> tuple[list[SegmentRule], list[str]]:
    """Recover the rule behind every policy row of a built stem.

    Each version's profile lists only its own changes, and the next version
    builds on the older version's *buttons*. Those buttons are frozen: when an
    upstream change shifts RNG or resources they stop joining, even where a
    reactive Skill produced them. Flattening reads the stem's ledger, finds the
    rule that made each row (the ledger names the controller or override file
    that ran), and returns them as one list a new build can re-run live.

    Only rows whose executor actually ran in that build are recovered. A
    ``saved+idle``/``saved-trim`` row is a retimed copy of older buttons; its
    rule may be faster live but leaves a different state, which broke the
    no-Spazer pit hops at row 48 on the first V10 mainline try. Those rows stay
    tape (the builder still tries their controller if the copy stops joining).

    Returns ``(rules, problems)``; a row whose rule cannot be pinned down is
    reported in ``problems`` and left to the source tape.
    """
    import numpy as np

    report, actions, slices = _row_slices(stem)
    index = _profile_rule_index(search_dirs)
    rules: list[SegmentRule] = []
    problems: list[str] = []
    for row in report["rows"]:
        rid = row.get("policy_rule_id")
        if not rid or int(row["row"]) < from_row:
            continue
        ran = str(row.get("method", ""))
        if not (ran == "room-controller" or ran.startswith(("override:", "skill:"))):
            continue
        span = tuple(row.get("replaced_rows") or (row["row"], row["row"]))
        cands = [(p, r) for p, r in index.get(rid, ()) if (int(r["start_row"]), int(r["end_row"])) == span]
        method = str(row.get("method", ""))
        chosen: dict[str, Any] | None = None
        if row.get("policy_target"):
            chosen = next((r for _, r in cands if r.get("target") == row["policy_target"]), None)
        elif method.startswith("override:"):
            name = method.split(":", 1)[1]
            off, n, _ = slices[int(row["row"])]
            body = actions[off : off + n]
            for _, r in cands:
                if r.get("mode") != "override" or Path(str(r.get("target"))).name != name:
                    continue
                p = Path(str(r["target"]))
                p = p if p.is_absolute() else GAME_DIR / p
                if p.is_file():
                    saved = np.load(p)["actions"]
                    k = min(len(saved), len(body))
                    if np.array_equal(saved[:k], body[:k]):
                        chosen = r
                        break
        elif row.get("controller_id"):
            want = resolve_skill(str(row["controller_id"]))[0]
            for _, r in cands:
                if r.get("mode") == "skill" and r.get("target"):
                    try:
                        if resolve_skill(str(r["target"]))[0] is want:
                            chosen = r
                            break
                    except (KeyError, AttributeError, ImportError):
                        continue
            if chosen is None and cands:
                # The ledger's controller is authoritative; keep the rule's rooms and contracts.
                chosen = dict(cands[0][1]) | {"mode": "skill", "target": str(row["controller_id"])}
        if chosen is None:
            problems.append(f"row {row['row']} {rid} ({method}): no defining rule found")
            continue
        rules.append(SegmentRule.from_dict(dict(chosen) | {"enabled": True}))
    return rules, problems


def _row_slices(
    source_stem: Path, leg_plan: LegPlan | None = None,
) -> tuple[dict[str, Any], Any, dict[int, tuple[int, int, dict[str, Any]]]]:
    """Return (report, actions_array, {row_num: (offset, length, row_dict)})."""
    import numpy as np

    if leg_plan is not None and leg_plan.native_movie and source_stem.suffix.lower() == ".lsmv":
        from super_metroid.tas.lsmv import parse_lsmv

        digest = hashlib.sha256(source_stem.read_bytes()).hexdigest()
        if digest != leg_plan.source_sha256:
            raise ValueError(f"movie digest mismatch for {source_stem}")
        movie = parse_lsmv(source_stem)
        if movie.has_subframes or any(movie.resets):
            raise ValueError("route movie requires one SNES-12 input per frame and no resets")
        actions = np.asarray(movie.frames, dtype=np.int8)
        report = leg_plan.project(digest, len(actions))
        report.update(backend="lsnes", tape_sha256=hashlib.sha256(actions.tobytes()).hexdigest())
        for row in report["rows"]:
            row.update(method="source-movie", tape=leg_plan.source_stem, source_sha256=digest)
    else:
        report = json.loads(source_stem.with_suffix(".json").read_text())
        with np.load(source_stem.with_suffix(".npz")) as tape:
            actions = tape["actions"]
        if hashlib.sha256(actions.tobytes()).hexdigest() != report["tape_sha256"]:
            raise ValueError(f"tape digest mismatch for {source_stem}")
        if leg_plan is not None and leg_plan.native_movie:
            reference = json.loads((GAME_DIR / leg_plan.plan).read_text())
            if report.get("backend") != "lsnes" or report.get("route_id") != reference["route_id"]:
                raise ValueError(f"{source_stem} is not an lsnes tape for the {reference['route_id']} route")
        elif leg_plan is not None:
            report = leg_plan.project(report["tape_sha256"], len(actions))
    slices: dict[int, tuple[int, int, dict[str, Any]]] = {}
    offset = 0
    for r in report["rows"]:
        n = int(r["frames"])
        slices[int(r["row"])] = (offset, n, r)
        offset += n
    return report, actions, slices


def _policy_predecessor(rule: SegmentRule, slices: Mapping[int, tuple[int, int, dict[str, Any]]]) -> int:
    if rule.start_row not in slices:
        raise ValueError(f"{rule.rule_id}: row {rule.start_row} is absent from source tape")
    end = max(n for n in slices if n <= rule.end_row)
    meta = slices[end][2]
    if int(meta.get("replaced_rows", (end, end))[1]) != rule.end_row:
        raise ValueError(f"{rule.rule_id}: row {rule.end_row} is not a source tape boundary")
    return max((n for n in slices if n < rule.start_row), default=0)


def _step_actions_until_goal(
    env: Any,
    body: Any,
    target_room: int,
    *,
    continuation: bool = False,
    goal_phase: str | None = None,
    max_settle: int = 400,
    allow_zero_energy: bool = False,
    whole: bool = False,
) -> Any | None:
    """Play binary SNES-12 actions; return full executed array on settled reach.

    Stops at the first settled arrival unless ``whole``: then the body plays to
    its end first (a row that passes its exit room on the way, Ceres out and back).
    """
    import numpy as np
    from super_metroid.ram import GameplayPhase, parse_env_state

    start_room = parse_env_state(env, mode="nav").room_id
    early_stop = (not whole) and (not continuation) and (goal_phase is None) and (start_room != target_room)

    def reached(s: Any) -> bool:
        if goal_phase == "ending_or_credits":
            return s.phase.value == "ending_or_credits" and s.health > 0
        return _settled_policy_leave(s, target_room, goal_phase, allow_zero_energy=allow_zero_energy)

    executed = []
    st = parse_env_state(env, mode="nav")
    for action in body:
        env.step(action)
        executed.append(action)
        st = parse_env_state(env, mode="nav")
        if st.phase is GameplayPhase.DEATH_OR_GAME_OVER or (
            not allow_zero_energy and st.game_state == 8 and st.health <= 0
        ):
            return None
        if early_stop and reached(st):
            return np.asarray(executed, dtype=np.int8)

    if reached(st):
        return np.asarray(executed, dtype=np.int8)
    if continuation:
        return None
    idle = np.zeros(12, dtype=np.int8)
    for _ in range(max_settle):
        action = idle if st.room_id == target_room else body[-1]
        env.step(action)
        executed.append(action)
        st = parse_env_state(env, mode="nav")
        if st.phase is GameplayPhase.DEATH_OR_GAME_OVER or (not allow_zero_energy and st.health <= 0):
            return None
        if reached(st):
            return np.asarray(executed, dtype=np.int8)
    return None


def _retime_saved_row(
    env: Any,
    saved_body: Any,
    row_meta: Mapping[str, Any],
    *,
    max_delay: int = 24,
    whole: bool = False,
) -> tuple[Any | None, str, int]:
    """Try saved buttons verbatim, then small entry idle delays or trims (``whole``: see above)."""
    import numpy as np

    target = int(row_meta.get("to_room") or row_meta["room"], 16)
    cont = bool(row_meta.get("continuation"))
    gphase = row_meta.get("goal_phase")
    zero_energy = bool(row_meta.get("allow_zero_energy_on_exit"))
    snap = env.em.get_state()
    restores = 0
    idle = np.zeros((1, 12), dtype=np.int8)

    try:
        for delay in range(max_delay + 1):
            env.em.set_state(snap)
            restores += 1
            cand = saved_body if delay == 0 else np.concatenate((np.repeat(idle, delay, axis=0), saved_body))
            found = _step_actions_until_goal(
                env, cand, target, continuation=cont, goal_phase=gphase, allow_zero_energy=zero_energy,
                whole=whole,
            )
            if found is not None:
                return found, f"saved+idle:{delay}", restores
        for trim in range(1, min(max_delay + 1, len(saved_body))):
            env.em.set_state(snap)
            restores += 1
            found = _step_actions_until_goal(
                env, saved_body[trim:], target, continuation=cont, goal_phase=gphase,
                allow_zero_energy=zero_energy, whole=whole,
            )
            if found is not None:
                return found, f"saved-trim:{trim}", restores
        return None, "failed", restores
    finally:
        env.em.set_state(snap)


def _diagnose_rejoin_failure(
    env: Any,
    saved_body: Any,
    row: Mapping[str, Any],
    *,
    max_delay: int,
    skill_attempted: str | None = None,
    skill_error: str | None = None,
    skill_leave: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], int]:
    """Capture actionable diagnostics on a failed row rejoin without mutating env."""
    from super_metroid.ram import GameplayPhase, parse_env_state

    snap = env.em.get_state()
    entry = _state_summary(env)
    want_room = str(row.get("to_room") or row["room"])
    rooms_visited = [entry["room"]]
    died_at: int | None = None
    end_state: dict[str, Any] | None = None
    try:
        for idx, action in enumerate(saved_body):
            env.step(action)
            st = parse_env_state(env, mode="nav")
            rm = f"0x{st.room_id:04X}"
            if rm != rooms_visited[-1]:
                rooms_visited.append(rm)
            if st.phase is GameplayPhase.DEATH_OR_GAME_OVER or (
                not row.get("allow_zero_energy_on_exit") and st.game_state == 8 and st.health <= 0
            ):
                died_at = idx + 1
                end_state = _state_summary(env)
                break
        if end_state is None:
            end_state = _state_summary(env)
    finally:
        env.em.set_state(snap)

    if entry["room"] != row["room"]:
        hint = f"entry room mismatch: arrived in {entry['room']} instead of {row['room']}"
    elif skill_error:
        hint = f"live skill {skill_attempted} raised {skill_error}; verbatim tape " + (
            f"died at f={died_at}" if died_at is not None else f"ended in {end_state['room']} xy={end_state['xy']} E={end_state['energy']}"
        )
    elif skill_leave is not None:
        hint = (
            f"live skill {skill_attempted} left unsettled/wrong room {skill_leave['room']} "
            f"gs={skill_leave['game_state']} door={skill_leave['door_transition']} E={skill_leave['energy']} (want {want_room})"
        )
    elif died_at is not None:
        hint = (
            f"saved tape died at row frame {died_at}/{len(saved_body)} in {end_state['room']} "
            f"xy={end_state['xy']} (entry E={entry['energy']}, M={entry['missiles']}, S={entry['supers']})"
        )
    elif end_state["room"] != want_room:
        hint = (
            f"saved tape ended in {end_state['room']} xy={end_state['xy']} pose={end_state['pose']} "
            f"E={end_state['energy']} M={end_state['missiles']} S={end_state['supers']} instead of {want_room}; "
            f"visited {'->'.join(rooms_visited)}"
        )
    else:
        hint = (
            f"saved tape reached {want_room} but did not settle "
            f"(gs={end_state['game_state']} door={end_state['door_transition']} xy={end_state['xy']} E={end_state['energy']})"
        )

    diag = {
        "row": int(row["row"]),
        "name": row.get("name"),
        "expected_from_room": row["room"],
        "expected_to_room": want_room,
        "entry": entry,
        "expected_baseline_leave": {
            "energy": row.get("energy"),
            "leave_x": row.get("leave_x"),
            "leave_y": row.get("leave_y"),
        },
        "max_delay_tried": max_delay,
        "skill_attempted": skill_attempted,
        "skill_error": skill_error,
        "skill_leave": dict(skill_leave) if skill_leave is not None else None,
        "verbatim_replay": {
            "frames": len(saved_body),
            "died_at_frame": died_at,
            "rooms_visited": rooms_visited,
            "end_state": end_state,
        },
        "suggested_rule": {
            "start_row": int(row["row"]),
            "end_row": int(row["row"]),
            "from_room": row["room"],
            "to_room": row.get("to_room"),
            "mode": "skill",
        },
        "hint": hint,
    }
    return diag, 1


def _rejoin_row_with_diag(
    env: Any, body: Any, row: Mapping[str, Any], *, max_delay: int,
) -> tuple[Any | None, str, int, dict[str, Any] | None]:
    from super_metroid.ram import parse_env_state
    from super_metroid.splice.assemble import _chain_controller, _record_chain_controller

    skill = row.get("controller_id") if row.get("policy_rule_id") else None
    restores = 0
    if not skill:
        found, method, restores = _retime_saved_row(env, body, row, max_delay=max_delay)
        if found is not None:
            return found, method, restores, None
    snap = env.em.get_state()
    skill_error: str | None = None
    skill_leave: dict[str, Any] | None = None
    result = None
    try:
        if skill:
            play, _ = resolve_skill(skill)
            result = _record_chain_controller(
                env, play, allow_zero_energy=bool(row.get("allow_zero_energy_on_exit")),
            )
        else:
            result = _chain_controller(env, row)
        if result is not None:
            leave = parse_env_state(env, mode="nav")
            target = int(row.get("to_room") or row["room"], 16)
            if not _settled_policy_leave(
                leave, target, row.get("goal_phase"),
                allow_zero_energy=bool(row.get("allow_zero_energy_on_exit")),
            ):
                skill_leave = _state_summary(env)
                result = None
    except (RuntimeError, TimeoutError, ValueError, KeyError) as exc:
        skill_error = f"{type(exc).__name__}: {exc}"
        result = None
    finally:
        env.em.set_state(snap)
        restores += 1
    if result is not None:
        return result[0], "room-controller", restores + result[1], None
    if skill:
        found, method, extra = _retime_saved_row(env, body, row, max_delay=max_delay)
        restores += extra
        if found is not None:
            return found, method, restores, None
    diag, diag_restores = _diagnose_rejoin_failure(
        env,
        body,
        row,
        max_delay=max_delay,
        skill_attempted=skill,
        skill_error=skill_error,
        skill_leave=skill_leave,
    )
    return None, "failed", restores + diag_restores, diag


def _rejoin_row(
    env: Any, body: Any, row: Mapping[str, Any], *, max_delay: int,
) -> tuple[Any | None, str, int]:
    found, method, restores, _ = _rejoin_row_with_diag(env, body, row, max_delay=max_delay)
    return found, method, restores


def summarize_tape_dependencies(
    rows: Sequence[Mapping[str, Any]],
    *,
    source_rows: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Summarize controller coverage, tape frames removed, and surviving tape rows."""
    controller_frames = 0
    override_frames = 0
    tape_frames = 0
    surviving_tape_rows: list[dict[str, Any]] = []
    replaced_row_ids: set[int] = set()
    replaced_skill_frames = 0

    for r in rows:
        n = int(r["frames"])
        method = str(r.get("method", ""))
        is_ctrl = (
            method == "room-controller"
            or method.startswith(("skill:", "policy:"))
            or bool(r.get("controller_id"))
        )
        if is_ctrl:
            controller_frames += n
            if r.get("policy_rule_id"):
                span = r.get("replaced_rows") or (r["row"], r["row"])
                replaced_row_ids.update(range(int(span[0]), int(span[1]) + 1))
                replaced_skill_frames += n
        elif method.startswith("override:"):
            override_frames += n
            surviving_tape_rows.append({
                "row": int(r["row"]), "frames": n, "method": method,
                "name": r.get("name"), "tape": r.get("tape"),
            })
        else:
            tape_frames += n
            surviving_tape_rows.append({
                "row": int(r["row"]), "frames": n, "method": method,
                "name": r.get("name"), "tape": r.get("tape"),
            })

    total_frames = controller_frames + override_frames + tape_frames
    # Group surviving tape/override rows into compact contiguous spans.
    spans: list[dict[str, Any]] = []
    for item in surviving_tape_rows:
        if spans and item["row"] == spans[-1]["end_row"] + 1 and item["tape"] == spans[-1]["tape"]:
            spans[-1]["end_row"] = item["row"]
            spans[-1]["frames"] += item["frames"]
            spans[-1]["row_count"] += 1
            if item["method"] not in spans[-1]["methods"]:
                spans[-1]["methods"].append(item["method"])
        else:
            spans.append({
                "start_row": item["row"],
                "end_row": item["row"],
                "row_count": 1,
                "frames": item["frames"],
                "tape": item["tape"],
                "methods": [item["method"]],
            })

    out: dict[str, Any] = {
        "total_frames": total_frames,
        "controller_frames": controller_frames,
        "controller_pct": round(100.0 * controller_frames / (total_frames or 1), 2),
        "override_frames": override_frames,
        "tape_frames": tape_frames,
        "non_controller_frames": override_frames + tape_frames,
        "surviving_tape_row_count": len(surviving_tape_rows),
        "surviving_tape_spans": spans,
    }
    if source_rows is not None:
        max_row = max((int((r.get("replaced_rows") or (r["row"], r["row"]))[-1]) for r in rows), default=0)
        src_scoped = [r for r in source_rows if int(r["row"]) <= max_row]
        src_ctrl = sum(int(r["frames"]) for r in src_scoped if str(r.get("method", "")) == "room-controller" or r.get("controller_id"))
        src_total = sum(int(r["frames"]) for r in src_scoped)
        src_non_ctrl = src_total - src_ctrl
        out["baseline_scoped_frames"] = src_total
        out["baseline_controller_frames"] = src_ctrl
        out["baseline_non_controller_frames"] = src_non_ctrl
        out["tape_frames_removed"] = src_non_ctrl - (override_frames + tape_frames)
        out["replaced_span_baseline_tape_frames"] = sum(
            int(r["frames"]) for r in src_scoped
            if int(r["row"]) in replaced_row_ids and not (str(r.get("method", "")) == "room-controller" or r.get("controller_id"))
        )
        out["replaced_span_skill_frames"] = replaced_skill_frames
    return out


def _execute_rule(
    env: Any,
    rule: SegmentRule,
    source_actions: Any,
    slices: Mapping[int, tuple[int, int, dict[str, Any]]],
) -> tuple[Any, str, int]:
    """Run one rule (tape, skill, or override) from the current live state."""
    import numpy as np
    from super_metroid.splice.assemble import _record_chain_controller

    if rule.mode == "tape":
        chunks = []
        for rnum in range(rule.start_row, rule.end_row + 1):
            if rnum in slices:
                off, n, _ = slices[rnum]
                chunks.append(source_actions[off : off + n])
        body = np.concatenate(chunks, axis=0)
        for act in body:
            env.step(act)
        return body, "tape", 0

    if rule.mode == "skill":
        if not rule.target:
            raise ValueError(f"skill rule {rule.rule_id!r} missing target")
        play_fn, skill_id = resolve_skill(rule.target)
        leave = slices.get(rule.end_row, (0, 0, {}))[2]  # a source tape may fold rows into one
        actions, restores = _record_chain_controller(
            env, play_fn, allow_zero_energy=bool(leave.get("allow_zero_energy_on_exit")),
        )
        return actions, f"skill:{skill_id}", restores

    if rule.mode == "override":
        if not rule.target:
            raise ValueError(f"override rule {rule.rule_id!r} missing target")
        p = Path(rule.target)
        if not p.is_absolute():
            p = GAME_DIR / p
        body = np.load(p)["actions"]
        target = int(rule.to_room or rule.from_room, 16)
        leave = slices.get(rule.end_row, (0, 0, {}))[2]  # a source tape may fold rows into one
        found = _step_actions_until_goal(
            env, body, target, goal_phase=leave.get("goal_phase"),
            allow_zero_energy=bool(leave.get("allow_zero_energy_on_exit")),
        )
        if found is None:
            raise RuntimeError(f"override {p} did not reach {rule.to_room or rule.from_room}")
        return found, f"override:{p.name}", 0

    raise ValueError(f"unsupported rule mode {rule.mode!r}")


def _state_summary(env: Any) -> dict[str, Any]:
    from super_metroid.ram import parse_env_state

    st = parse_env_state(env, mode="full")
    return {
        "room": f"0x{st.room_id:04X}",
        "xy": [st.samus_x, st.samus_y],
        "pose": st.pose,
        "game_state": st.game_state,
        "door_transition": st.door_transition,
        "energy": st.health,
        "max_energy": st.max_health,
        "reserve": st.reserve_health,
        "missiles": st.missiles,
        "max_missiles": st.max_missiles,
        "supers": st.super_missiles,
        "max_supers": st.max_super_missiles,
        "power_bombs": st.power_bombs,
        "max_power_bombs": st.max_power_bombs,
        "selected_item": st.selected_item,
        "items": f"0x{st.collected_items:04X}",
        "beams": f"0x{st.collected_beams:04X}",
    }


def ab_test_policy_rule(
    policy: RoutePolicy,
    rule_id: str,
    *,
    source_stem: Path,
    checkpoint_dir: Path | None = None,
    follow_rows: int | None = None,
    max_delay: int = 24,
    save_npz: Path | None = None,
) -> dict[str, Any]:
    """Run a local A/B test comparing a rule's candidate vs baseline tape.

    Reconstructs the selected tape's natural entry on a cache miss and uses
    that entry to compare the candidate and its downstream join with source.
    """
    import numpy as np
    from retro_harness.env import read_state_bytes
    from super_metroid.dev.common import make_dev_env, tape_backend
    from super_metroid.ram import parse_env_state
    from super_metroid.splice.assemble import _guard_writes

    rule = policy.rule_by_id(rule_id)
    n_follow = rule.follow_rows if follow_rows is None else follow_rows
    leg_plan = policy.leg_plan if source_stem.suffix.lower() == ".lsmv" else None
    report, source_actions, slices = _row_slices(source_stem, leg_plan)
    backend = tape_backend(report)
    predecessor = _policy_predecessor(rule, slices)
    ckpt_dir = checkpoint_dir or checkpoint_dir_for(report["tape_sha256"], backend=backend)
    ckpt = ckpt_dir / f"row{predecessor:03d}_leave.state"
    all_row_nums = [int(r["row"]) for r in report["rows"]]
    downstream_nums = [n for n in all_row_nums if n > rule.end_row][:n_follow]

    env = make_dev_env(backend=backend)
    env.reset()
    restore_writes = _guard_writes(env)
    try:
        if ckpt.is_file():
            ckpt_bytes = read_state_bytes(ckpt)
            env.em.set_state(ckpt_bytes)
        else:
            for action in source_actions[:slices[rule.start_row][0]]:
                env.step(action)
            ckpt_bytes = env.em.get_state()
            save_checkpoint(ckpt, ckpt_bytes)

        # 1. Baseline (old tape code)
        entry_summary = _state_summary(env)
        if int(rule.from_room, 16) and entry_summary["room"] != rule.from_room:
            raise ValueError(f"{rule.rule_id}: entered {entry_summary['room']}, expected {rule.from_room}")
        base_seg_frames = 0
        for rnum in range(rule.start_row, rule.end_row + 1):
            if rnum in slices:
                off, n, _ = slices[rnum]
                for act in source_actions[off : off + n]:
                    env.step(act)
                base_seg_frames += n
        base_leave = _state_summary(env)
        base_follow_frames = 0
        for rnum in downstream_nums:
            off, n, _ = slices[rnum]
            for act in source_actions[off : off + n]:
                env.step(act)
            base_follow_frames += n
        base_end = _state_summary(env)

        # 2. Candidate (new skill / override)
        env.em.set_state(ckpt_bytes)
        cand_error: str | None = None
        cand_method = "failed"
        cand_restores = 0
        cand_seg_frames = 0
        cand_actions: Any = None
        cand_leave: dict[str, Any] | None = None
        cand_follow_frames = 0
        downstream_results: list[dict[str, Any]] = []
        downstream_ok = False
        cand_end: dict[str, Any] | None = None

        try:
            if rule.entry_contract is not None:
                entry_errs = rule.entry_contract.check(entry_summary)
                if entry_errs:
                    raise RuntimeError(f"entry contract failed: {'; '.join(entry_errs)}")
            cand_actions, cand_method, cand_restores = _execute_rule(env, rule, source_actions, slices)
            cand_seg_frames = len(cand_actions)
            cand_leave = _state_summary(env)
            want_room = rule.to_room or rule.from_room
            leave_row = slices[rule.end_row][2]
            leave_state = parse_env_state(env, mode="nav")
            if not _settled_policy_leave(
                leave_state, int(want_room, 16), leave_row.get("goal_phase"),
                allow_zero_energy=bool(leave_row.get("allow_zero_energy_on_exit")),
            ):
                raise RuntimeError(
                    f"candidate left in {cand_leave['room']} gs={cand_leave['game_state']} "
                    f"door={cand_leave['door_transition']}, expected settled {want_room}"
                )
            if rule.exit_contract is not None:
                exit_errs = rule.exit_contract.check(cand_leave)
                if exit_errs:
                    raise RuntimeError(f"exit contract failed: {'; '.join(exit_errs)}")
            if "loadout_on_exit" in leave_row:
                errors = check_leg_leave(leave_row, leave_state)
                if errors:
                    raise RuntimeError(f"route leg leave mismatch: {', '.join(errors)}")
            if save_npz is not None:
                save_npz.parent.mkdir(parents=True, exist_ok=True)
                np.savez_compressed(save_npz, actions=np.asarray(cand_actions, dtype=np.int8))

            # Verify downstream Join / Sync across follow_rows.
            downstream_ok = True
            for rnum in downstream_nums:
                off, n, meta = slices[rnum]
                saved_body = source_actions[off : off + n]
                found, method, r_cnt, diag = _rejoin_row_with_diag(env, saved_body, meta, max_delay=max_delay)
                cand_restores += r_cnt
                if found is None:
                    downstream_ok = False
                    downstream_results.append({
                        "row": rnum, "name": meta["name"], "ok": False, "method": "failed",
                        "baseline_frames": n, "candidate_frames": None,
                        "diagnostics": diag,
                    })
                    break
                for act in found:
                    env.step(act)
                if "loadout_on_exit" in meta:
                    errors = check_leg_leave(meta, parse_env_state(env, mode="nav"))
                    if errors:
                        raise RuntimeError(f"downstream row {rnum}: {', '.join(errors)}")
                cand_follow_frames += len(found)
                downstream_results.append({
                    "row": rnum, "name": meta["name"], "ok": True, "method": method,
                    "baseline_frames": n, "candidate_frames": len(found),
                    "delta_frames": n - len(found),
                })
            cand_end = _state_summary(env)
        except Exception as exc:
            cand_error = f"{type(exc).__name__}: {exc}"
    finally:
        restore_writes()
        env.close()

    base_total = base_seg_frames + base_follow_frames
    cand_total = cand_seg_frames + cand_follow_frames
    local_saved = (base_seg_frames - cand_seg_frames) if cand_error is None else None
    net_saved = (base_total - cand_total) if (cand_error is None and downstream_ok) else None
    verdict = "PASS" if (cand_error is None and downstream_ok) else "FAIL"

    return {
        "schema_version": 1,
        "kind": "policy_rule_ab",
        "backend": backend,
        "policy_id": policy.policy_id,
        "rule": rule.to_dict(),
        "checkpoint": str(ckpt),
        "entry": entry_summary,
        "verdict": verdict,
        "error": cand_error,
        "candidate_method": cand_method,
        "rollout_restores": cand_restores,
        "baseline": {
            "segment_frames": base_seg_frames,
            "follow_frames": base_follow_frames,
            "total_frames": base_total,
            "leave": base_leave,
            "end": base_end,
        },
        "candidate": {
            "segment_frames": cand_seg_frames,
            "follow_frames": cand_follow_frames,
            "total_frames": cand_total,
            "leave": cand_leave,
            "end": cand_end,
        },
        "local_frames_saved": local_saved,
        "local_seconds_saved": None if local_saved is None else round(local_saved / FPS_CONVENTION, 2),
        "net_frames_saved": net_saved,
        "net_seconds_saved": None if net_saved is None else round(net_saved / FPS_CONVENTION, 2),
        "energy_delta_at_end": (
            None if (cand_end is None) else cand_end["energy"] - base_end["energy"]
        ),
        "downstream_results": downstream_results,
    }


def _settled_policy_leave(
    state: Any, target: int, goal_phase: str | None, *, allow_zero_energy: bool = False,
) -> bool:
    if state.room_id != target or (state.health <= 0 and not allow_zero_energy):
        return False
    if goal_phase == "ending_or_credits":
        return state.phase.value == goal_phase
    return state.game_state == 8 and not state.door_transition


def build_policy_chain(
    policy: RoutePolicy,
    *,
    source_stem: Path,
    out_stem: Path,
    prefix_stem: Path | None = None,
    max_delay: int = 24,
    checkpoint_dir: Path | None = None,
    use_checkpoint_seed: bool = True,
    verify_power_on: bool = True,
    through_row: int | None = None,
    checkpoint_rows: Sequence[int] = (),
) -> dict[str, Any]:
    """Materialize a full power-on Clean candidate master tape from a RoutePolicy.

    Untouched rows copy verbatim buttons from ``source_stem``; active rules run
    their live Skills/overrides and collapse bypassed detour rows cleanly.
    An optional ``prefix_stem`` supplies the rows before the first active rule.
    When ``use_checkpoint_seed`` is True and the source's predecessor checkpoint
    exists, the development build phase copies the verified prefix buttons and
    builds the suffix directly from that checkpoint (~10x faster iteration);
    ``verify_power_on=True`` then proves the entire combined tape from
    ``retro.State.NONE`` with zero loads, zero RAM writes, and zero deaths.
    """
    import numpy as np
    from retro_harness.env import read_state_bytes, write_state_bytes
    from super_metroid.combat.escape import finish_controller_for, play_credits_tail
    from super_metroid.dev.common import endpoint_digest, make_dev_env, tape_backend
    from super_metroid.ram import credits_complete, parse_env_state
    from super_metroid.routes.tips import play_hops
    from super_metroid.splice.assemble import (
        AssemblyHop,
        _chain_session,
        _guard_writes,
        _record_chain_controller,
        replay_tape_chain,
    )

    if not out_stem.name.endswith("_clean"):
        raise ValueError("policy build requires a _clean output stem")
    if out_stem.resolve() == source_stem.resolve():
        raise ValueError("out_stem must differ from source_stem (never overwrite baseline directly)")
    if prefix_stem is not None and out_stem.resolve() == prefix_stem.resolve():
        raise ValueError("out_stem must differ from prefix_stem")

    rom_bytes = SHARED_ROM.read_bytes()
    rom_sha1 = hashlib.sha1(rom_bytes).hexdigest()
    if rom_sha1 != VANILLA_ROM_SHA1:
        raise ValueError(f"vanilla ROM required ({VANILLA_ROM_SHA1}), got {rom_sha1}")

    source_report, source_actions, slices = _row_slices(source_stem, policy.leg_plan)
    backend = tape_backend(source_report)
    native_movie = bool(policy.leg_plan and policy.leg_plan.native_movie)
    checkpoint_rows = set(checkpoint_rows)
    if checkpoint_rows:
        if not checkpoint_rows.issubset(slices) or any(
            through_row is not None and row > through_row for row in checkpoint_rows
        ):
            raise ValueError("checkpoint rows must belong to this build")
        use_checkpoint_seed = False
    active_rules = policy.active_rules()
    if policy.leg_plan is not None:
        if prefix_stem is not None:
            raise ValueError("leg plans take their prefix from the policy's pinned source tape")
        use_checkpoint_seed = False  # Legacy row checkpoints use the source tape's row numbering.
        for rule in active_rules:
            row = slices.get(rule.start_row)
            if (
                row is None or (row[1] != 0 and not native_movie) or rule.start_row != rule.end_row
                or (rule.from_room, rule.to_room) != (row[2]["room"], row[2]["to_room"])
            ):
                raise ValueError(f"{rule.rule_id}: expected one replaceable leg with matching rooms")
    if through_row is not None:
        boundaries = {meta.get("replaced_rows", (n, n))[1] for n, (_, _, meta) in slices.items()}
        if through_row not in boundaries:
            raise ValueError(f"row {through_row} is not a source tape boundary")
        if any(rule.start_row <= through_row < rule.end_row for rule in active_rules):
            raise ValueError(f"row {through_row} cuts through an active policy rule")
        active_rules = [rule for rule in active_rules if rule.end_row <= through_row]
    predecessors = {rule.start_row: _policy_predecessor(rule, slices) for rule in active_rules}
    active_by_start = {rule.start_row: rule for rule in active_rules}
    first_active = min(active_by_start, default=None)
    prefix_report, prefix_actions, prefix_slices = source_report, source_actions, slices
    prefix_boundary = 0
    if policy.leg_plan is not None and not native_movie:
        prefix_rows = [
            row for row in source_report["rows"]
            if row["frames"] and (through_row is None or row["row"] <= through_row)
        ]
        prefix_end = prefix_boundary = int(prefix_rows[-1]["row"])
    elif prefix_stem is not None:
        prefix_report, prefix_actions, prefix_slices = _row_slices(prefix_stem)
        tape_backend(prefix_report)
        prefix_rows = [
            row for row in prefix_report["rows"]
            if first_active is None or int(row["row"]) < first_active
        ]
        if not prefix_rows:
            raise ValueError("prefix tape has no rows before the first active rule")
        prefix_end = int(prefix_rows[-1]["row"])
        prefix_meta = prefix_rows[-1]
        prefix_boundary = int(prefix_meta.get("replaced_rows", (prefix_end, prefix_end))[-1])
        source_by_boundary = {
            int(meta.get("replaced_rows", (n, n))[-1]): meta for n, (_, _, meta) in slices.items()
        }
        source_meta = source_by_boundary.get(prefix_boundary)
        if source_meta is None:
            raise ValueError(f"prefix boundary row {prefix_boundary} is not a source tape boundary")
        if first_active is not None:
            source_end = predecessors[first_active]
            source_end_boundary = int(slices[source_end][2].get("replaced_rows", (source_end, source_end))[-1])
            if prefix_boundary > source_end_boundary:
                raise ValueError("prefix tape passes the first active rule")
        if (prefix_meta.get("to_room") or prefix_meta.get("room")) != (
            source_meta.get("to_room") or source_meta.get("room")
        ):
            raise ValueError("prefix tape exit room does not match source boundary room")
    elif not native_movie:
        prefix_rows = [
            row for row in prefix_report["rows"]
            if first_active is not None and int(row["row"]) < first_active
        ]
        prefix_end = int(prefix_rows[-1]["row"]) if prefix_rows else 0
        if prefix_rows:
            prefix_boundary = int(prefix_rows[-1].get("replaced_rows", (prefix_end, prefix_end))[-1])
    else:
        prefix_rows = []
        prefix_end = 0
    skipped_rows: set[int] = set()
    for r in active_rules:
        for n in range(r.start_row + 1, r.end_row + 1):
            skipped_rows.add(n)

    out_stem.parent.mkdir(parents=True, exist_ok=True)
    report_path = out_stem.with_suffix(".json")
    tape_path = out_stem.with_suffix(".npz")
    if report_path.exists() or tape_path.exists():
        raise FileExistsError(f"{out_stem} already exists. Choose a new --stem for this build.")

    ledger: list[dict[str, Any]] = []
    master: list[Any] = []
    rule_summaries: list[dict[str, Any]] = []
    rollout_restores = 0
    started = time.monotonic()

    env = make_dev_env(backend=backend)
    env.reset()
    restore_writes = _guard_writes(env)
    session = _chain_session(env)
    splits: list[Any] = []

    def commit(actions_arr: Any, label: str, target: int, *, finish: bool = False) -> int:
        extra = []

        def play(live: Any) -> None:
            for act in actions_arr:
                live.step(act, label)
            if finish:
                # The published movie ends on the last boarding input.
                idle = np.zeros(12, dtype=np.int8)
                for _ in range(1800):
                    if _settled_policy_leave(live.state, target, "ending_or_credits"):
                        break
                    live.step(idle, label)
                    extra.append(idle)

        play_hops(session, splits, [AssemblyHop(label, play, session.state.room_id, target, label, label)])
        master.extend(actions_arr)
        master.extend(extra)
        return len(actions_arr) + len(extra)

    diverged_from_source = prefix_stem is not None
    stopped: dict[str, Any] | None = None

    ckpt_dir = checkpoint_dir or checkpoint_dir_for(prefix_report["tape_sha256"], backend=backend)
    seed_ckpt = (
        ckpt_dir / f"row{prefix_end:03d}_leave.state"
        if use_checkpoint_seed and prefix_end
        else None
    )
    seeded_prefix = seed_ckpt is not None and seed_ckpt.is_file()
    saved_checkpoints = {}
    checkpoint_endpoint: tuple[int, str] | None = None

    def bank_checkpoint(row: int) -> None:
        nonlocal checkpoint_endpoint
        if row in checkpoint_rows:
            checkpoint_endpoint = (session.frame, endpoint_digest(env))
            saved_checkpoints[row] = env.em.get_state()

    try:
        for prefix_row in prefix_rows:
            rnum = int(prefix_row["row"])
            off, n, _ = prefix_slices[rnum]
            body = prefix_actions[off : off + n]
            if seeded_prefix:
                master.extend(body)
            else:
                target = int(prefix_row.get("to_room") or prefix_row["room"], 16)
                commit(body, f"policy:row:{rnum}", target)
            if policy.leg_plan is not None:
                st = session.state
                if not _settled_policy_leave(
                    st, target, prefix_row.get("goal_phase"),
                    allow_zero_energy=bool(prefix_row.get("allow_zero_energy_on_exit")),
                ):
                    raise ValueError(f"source tape missed settled leave at row {rnum}")
                errors = check_leg_leave(prefix_row, st)
                if errors:
                    raise ValueError(f"source tape leave mismatch at row {rnum}: {', '.join(errors)}")
                prefix_row = dict(prefix_row, energy=st.health, max_energy=st.max_health,
                                  leave_x=st.samus_x, leave_y=st.samus_y)
            ledger.append(dict(prefix_row))
            if not seeded_prefix:
                bank_checkpoint(rnum)
        if seeded_prefix:
            env.em.set_state(read_state_bytes(seed_ckpt))
            session.frame = len(master)
            session.state = parse_env_state(env, frame=session.frame, mode="nav")
            print(
                f"[policy] seeded prefix through row {prefix_end} ({len(master):,}f) "
                f"from {seed_ckpt.name}; building suffix...",
                flush=True,
            )

        def _stop_rule(row: int, rule_id: str, error: str, diag: dict[str, Any]) -> dict[str, Any]:
            print(f"[policy] STOP at row {row} ({rule_id}): {error}", flush=True)
            return {"row": row, "rule_id": rule_id, "error": error, "diagnostics": diag}

        def _state_ledger(st: Any, snap: Mapping[str, Any]) -> dict[str, Any]:
            return {
                "energy": st.health, "max_energy": st.max_health,
                "missiles": snap["missiles"], "max_missiles": snap["max_missiles"],
                "supers": snap["supers"], "max_supers": snap["max_supers"],
                "power_bombs": snap["power_bombs"], "items": snap["items"], "beams": snap["beams"],
                "leave_x": st.samus_x, "leave_y": st.samus_y,
            }

        for src_row in source_report["rows"]:
            rnum = int(src_row["row"])
            if through_row is not None and rnum > through_row:
                break
            if prefix_rows and rnum <= prefix_boundary:
                continue
            if rnum in skipped_rows:
                continue

            if rnum in active_by_start:
                rule = active_by_start[rnum]
                allow_zero_energy = bool(src_row.get("allow_zero_energy_on_exit"))
                base_frames = (
                    sum(slices[n][1] for n in range(rule.start_row, rule.end_row + 1) if n in slices)
                    if policy.leg_plan is None or native_movie else None
                )
                target = int(rule.to_room or rule.from_room, 16)
                entry_snap = _state_summary(env)
                if int(rule.from_room, 16) not in (0, session.state.room_id):
                    stopped = _stop_rule(
                        rnum, rule.rule_id,
                        f"expected entry {rule.from_room}, got {entry_snap['room']}",
                        {"entry": entry_snap, "phase": "entry_room"},
                    )
                    break
                if rule.entry_contract is not None:
                    entry_errs = rule.entry_contract.check(entry_snap)
                    if entry_errs:
                        stopped = _stop_rule(
                            rnum, rule.rule_id,
                            f"entry contract failed: {'; '.join(entry_errs)}",
                            {"entry": entry_snap, "phase": "entry_contract", "failures": entry_errs},
                        )
                        break
                snap = env.em.get_state()
                try:
                    cand_actions, cand_method, r_cnt = _execute_rule(env, rule, source_actions, slices)
                    rollout_restores += r_cnt
                    if policy.leg_plan is not None:
                        leave = parse_env_state(env, mode="nav")
                        if not cand_actions.size or not _settled_policy_leave(
                            leave, target, src_row["goal_phase"], allow_zero_energy=allow_zero_energy,
                        ):
                            raise RuntimeError(
                                f"executor missed settled leave 0x{target:04X}: "
                                f"room=0x{leave.room_id:04X}, game_state={leave.game_state}, E={leave.health}"
                            )
                        errors = check_leg_leave(src_row, leave)
                        if errors:
                            raise RuntimeError(f"route leg leave mismatch: {', '.join(errors)}")
                except (RuntimeError, TimeoutError, ValueError) as exc:
                    fail_state = _state_summary(env)
                    stopped = {
                        "row": rnum,
                        "rule_id": rule.rule_id,
                        "error": f"{type(exc).__name__}: {exc}",
                        "diagnostics": {"entry": entry_snap, "fail_state": fail_state, "phase": "execute"},
                    }
                    print(
                        f"[policy] STOP at row {rnum} ({rule.rule_id}): {stopped['error']} "
                        f"| fail_state={fail_state['room']} xy={fail_state['xy']} E={fail_state['energy']} "
                        f"M={fail_state['missiles']}/{fail_state['max_missiles']} S={fail_state['supers']}/{fail_state['max_supers']}",
                        flush=True,
                    )
                    break
                finally:
                    env.em.set_state(snap)
                    rollout_restores += 1
                commit(cand_actions, f"policy:{rule.rule_id}", target)
                st = session.state
                exit_snap = _state_summary(env)
                goal_phase = src_row.get("goal_phase")
                if policy.leg_plan is None and goal_phase != "ending_or_credits":
                    goal_phase = None  # the gunship row ends in the ending, not a settled room
                if not _settled_policy_leave(st, target, goal_phase, allow_zero_energy=allow_zero_energy):
                    stopped = _stop_rule(
                        rnum, rule.rule_id,
                        f"skill left in 0x{st.room_id:04X} gs={st.game_state} door={st.door_transition} E={st.health}",
                        {"entry": entry_snap, "exit": exit_snap, "phase": "exit_room"},
                    )
                    break
                if rule.exit_contract is not None:
                    exit_errs = rule.exit_contract.check(exit_snap)
                    if exit_errs:
                        stopped = _stop_rule(
                            rnum, rule.rule_id,
                            f"exit contract failed: {'; '.join(exit_errs)}",
                            {"entry": entry_snap, "exit": exit_snap, "phase": "exit_contract", "failures": exit_errs},
                        )
                        break
                end_meta = slices[rule.end_row][2] if rule.end_row in slices else src_row
                ledger.append({
                    **(src_row if policy.leg_plan is not None else {}),
                    "row": rnum,
                    "segment": src_row.get("segment"),
                    "hop_index": src_row.get("hop_index"),
                    "room": rule.from_room,
                    "to_room": rule.to_room,
                    "name": rule.name or src_row.get("name"),
                    "tape": src_row.get("tape"),
                    "source_start": src_row.get("source_start"),
                    "source_end": end_meta.get("source_end"),
                    "controller_id": rule.target if rule.mode == "skill" else None,
                    "continuation": bool(end_meta.get("continuation", False)),
                    "goal_phase": end_meta.get("goal_phase"),
                    "source_sha256": src_row.get("source_sha256"),
                    "frames": len(cand_actions),
                    "method": "room-controller" if rule.mode == "skill" else cand_method,
                    "policy_rule_id": rule.rule_id,
                    "policy_target": rule.target,
                    "replaced_rows": [rule.start_row, rule.end_row],
                    **_state_ledger(st, exit_snap),
                })
                saved = base_frames - len(cand_actions) if base_frames is not None else None
                rule_summaries.append({
                    "rule_id": rule.rule_id,
                    "rows": [rule.start_row, rule.end_row],
                    "baseline_frames": base_frames,
                    "candidate_frames": len(cand_actions),
                    "frames_saved": saved,
                    "seconds_saved": round(saved / FPS_CONVENTION, 2) if saved is not None else None,
                    "method": cand_method,
                    "energy_after": st.health,
                    "entry_state": entry_snap,
                    "exit_state": exit_snap,
                })
                bank_checkpoint(rnum)
                diverged_from_source = True
                comparison = f" vs {base_frames}f (saved {saved:+d}f / {saved/FPS_CONVENTION:+.2f}s)" if saved is not None else ""
                print(
                    f"[policy] {rule.rule_id} (rows {rule.start_row}..{rule.end_row}): "
                    f"{len(cand_actions)}f{comparison}, "
                    f"E={st.health}/{st.max_health} M={exit_snap['missiles']}/{exit_snap['max_missiles']} "
                    f"S={exit_snap['supers']}/{exit_snap['max_supers']} beams={exit_snap['beams']}",
                    flush=True,
                )
                continue

            if policy.leg_plan is not None and not src_row["frames"]:
                stopped = {
                    "row": rnum, "leg_index": src_row["leg_index"], "room": src_row["room"],
                    "name": src_row["name"], "error": "route leg has no enabled executor",
                }
                print(f"[policy] STOP at row {rnum}: {stopped['error']}", flush=True)
                break

            # Standard row: use verified source buttons verbatim if synchronized,
            # or retime / finish_controller if upstream policy shifted state.
            off, n, _ = slices[rnum]
            saved_body = source_actions[off : off + n]
            target = int(src_row.get("to_room") or src_row["room"], 16)
            method = str(src_row.get("method", "tape+idle:0"))
            chosen = saved_body

            if diverged_from_source:
                # Try live finish controller first for post-Rainbow rows (332-339).
                fin_ctrl = finish_controller_for(
                    session.state, src_row["room"], src_row.get("to_room"), src_row.get("goal_phase"),
                )
                if fin_ctrl is not None:
                    snap = env.em.get_state()
                    try:
                        chosen, r_cnt = _record_chain_controller(env, fin_ctrl)
                        rollout_restores += r_cnt
                        method = "room-controller"
                    finally:
                        env.em.set_state(snap)
                        rollout_restores += 1
                else:
                    found, retime_method, r_cnt, diag = _rejoin_row_with_diag(env, saved_body, src_row, max_delay=max_delay)
                    rollout_restores += r_cnt
                    if found is None:
                        stopped = {
                            "row": rnum,
                            "room": src_row["room"],
                            "name": src_row.get("name"),
                            "error": f"downstream row {rnum} ({src_row.get('name')}) failed to re-sync after policy change",
                            "diagnostics": diag,
                        }
                        hint = diag["hint"] if diag else stopped["error"]
                        print(f"[policy] STOP at row {rnum}: {stopped['error']}\n  -> {hint}", flush=True)
                        break
                    chosen = found
                    if retime_method != "saved+idle:0" or src_row.get("policy_rule_id"):
                        method = retime_method

            count = commit(
                chosen, f"policy:row:{rnum}", target,
                finish=native_movie and src_row.get("goal_phase") == "ending_or_credits",
            )
            st = session.state
            if policy.leg_plan is not None:
                errors = check_leg_leave(src_row, st)
                if not _settled_policy_leave(
                    st, target, src_row.get("goal_phase"),
                    allow_zero_energy=bool(src_row.get("allow_zero_energy_on_exit")),
                ):
                    errors.append(f"expected a settled leave, got gs={st.game_state} E={st.health}")
                if errors:
                    raise ValueError(f"source tape leave mismatch at row {rnum}: {', '.join(errors)}")
            row_snap = _state_summary(env)
            ledger.append(dict(src_row) | {"frames": count, "method": method, **_state_ledger(st, row_snap)})
            bank_checkpoint(rnum)

        credits_tail_frames = 0
        credits_done = False
        if stopped is None and ledger and ledger[-1].get("goal_phase") == "ending_or_credits":
            if not credits_complete(env):
                snap = env.em.get_state()
                try:
                    tail = play_credits_tail(env)
                finally:
                    env.em.set_state(snap)
                    rollout_restores += 1
                commit(tail, "policy:credits", session.state.room_id)
                credits_tail_frames = len(tail)
            credits_done = bool(credits_complete(env))

        actions_arr = np.asarray(master, dtype=np.int8).reshape((-1, 12))
        np.savez_compressed(tape_path, actions=actions_arr)
        tape_digest = hashlib.sha256(actions_arr.tobytes()).hexdigest()
        checkpoints = {}
        for row, state in saved_checkpoints.items():
            path = checkpoint_dir_for(tape_digest, backend=backend) / f"row{row:03d}_leave.state"
            save_checkpoint(path, state)
            checkpoints[str(row)] = str(path)
        out_report: dict[str, Any] = {
            "kind": "clean_tape_chain",
            "schema_version": 1,
            "backend": backend,
            "board": source_report.get("board"),
            "policy_id": policy.policy_id,
            **({"route_id": source_report["route_id"]} if policy.leg_plan is not None else {}),
            "source_stem": str(source_stem),
            **({"prefix_stem": str(prefix_stem)} if prefix_stem is not None else {}),
            "policy_rules_applied": rule_summaries,
            "tape_dependencies": summarize_tape_dependencies(
                ledger, source_rows=source_report["rows"] if policy.leg_plan is None else None,
            ),
            "rows": ledger,
            "rollout_restores": rollout_restores,
            "stopped": stopped,
            "credits_complete": credits_done,
            "credits_tail_frames": credits_tail_frames,
            "rom_sha1": rom_sha1,
            "rom_sha256": hashlib.sha256(rom_bytes).hexdigest(),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "total_frames": session.frame,
            "rooms_cleared": sum(bool(r.get("to_room")) and r["room"] != "0x0000" for r in ledger),
            "final_state": parse_env_state(env, frame=session.frame).to_dict(),
            "state_parse": "full_bank7e",
            "seconds": round(time.monotonic() - started, 2),
            "tape_sha256": tape_digest,
            "endpoint_sha256": checkpoint_endpoint[1] if (
                checkpoint_endpoint is not None and checkpoint_endpoint[0] == session.frame
            ) else endpoint_digest(env),
        }
        if checkpoints:
            out_report["checkpoints"] = checkpoints
        report_path.write_text(json.dumps(out_report, indent=2) + "\n")
        write_state_bytes(SCRATCH_STATE_DIR / f"{out_stem.name}.state", env.em.get_state())
    finally:
        restore_writes()
        env.close()

    # Independent loadless, write-free power-on proof (always required for acceptance)!
    if verify_power_on and stopped is None:
        proof = replay_tape_chain(stem=out_stem)
        if proof["success"]:
            out_report["build_endpoint_sha256"] = out_report["endpoint_sha256"]
            out_report["endpoint_sha256"] = proof["core_snapshot_sha256"]
        out_report["proof"] = proof
        out_report["credits_complete"] = bool(proof["credits_complete"])
        report_path.write_text(json.dumps(out_report, indent=2) + "\n")
    return out_report


def format_policy_list(profiles_dir: Path = PROFILES_DIR) -> str:
    lines = ["# Route Policies & Registered Skills", "", "## Route Profiles", ""]
    for pid in list_policy_ids(profiles_dir):
        pol = load_policy(pid, profiles_dir=profiles_dir)
        active = [r.rule_id for r in pol.active_rules()]
        if pol.leg_plan and pol.leg_plan.native_movie:
            empty_rules = "none (native movie baseline)"
        else:
            empty_rules = "none (pinned opening only)" if pol.leg_plan else "none (100% baseline tape)"
        lines.append(
            f"- **`{pol.policy_id}`** (`{pol.route_variant}`): {pol.description} "
            f"| active rules: {', '.join(f'`{a}`' for a in active) if active else empty_rules}"
        )
    lines.extend(["", "## Registered Restore-Free Skills", ""])
    for sid, entry in sorted(SKILL_REGISTRY.items()):
        lines.append(f"- **`{sid}`** (`{entry.module}:{entry.func}`): {entry.description}")
    return "\n".join(lines) + "\n"


def format_ab_report(ab: Mapping[str, Any]) -> str:
    rule = ab["rule"]
    base = ab["baseline"]
    cand = ab["candidate"]
    lines = [
        f"## A/B Result: `{rule['rule_id']}` ({ab['verdict']})",
        f"- **Rows:** {rule['start_row']}..{rule['end_row']} ({rule['from_room']} → {rule['to_room']}) | **Mode:** `{rule['mode']}` (`{rule['target']}`)",
        f"- **Checkpoint:** `{Path(ab['checkpoint']).name}` (entry E={ab['entry']['energy']}/{ab['entry']['max_energy']}, M={ab['entry']['missiles']}, S={ab['entry']['supers']}, PB={ab['entry']['power_bombs']})",
        f"- **Local segment:** {cand['segment_frames']:,}f vs {base['segment_frames']:,}f "
        f"(saved {ab['local_frames_saved']}f / {format_rta(ab['local_seconds_saved'])})" if ab["local_frames_saved"] is not None else f"- **Error:** {ab['error']}",
    ]
    if ab["net_frames_saved"] is not None:
        lines.append(
            f"- **Net through +{len(ab['downstream_results'])} follow rows:** "
            f"{cand['total_frames']:,}f vs {base['total_frames']:,}f "
            f"(**saved {ab['net_frames_saved']:+,}f / {ab['net_seconds_saved']:+.2f}s**, "
            f"energy delta {ab['energy_delta_at_end']:+d})"
        )
    for dr in ab["downstream_results"]:
        status = "OK" if dr["ok"] else "FAIL"
        lines.append(f"  - row {dr['row']} ({dr['name']}): {status} via `{dr['method']}` ({dr['candidate_frames']}f vs {dr['baseline_frames']}f)")
    return "\n".join(lines) + "\n"
