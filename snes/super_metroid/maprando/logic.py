"""sm-json-data Map Rando logic engine & room-node reachability (Basic through Insane+).

Loads the 261 room JSON definitions, helpers, weapons, enemies, and tech tree
from ``snes/super_metroid/refs/sm-json-data/`` together with MapRandomizer
v123b skill-assumption presets (Basic, Medium, Hard, Very Hard, Expert,
Expert+, Extreme, Extreme+, Insane, Insane+) from
``snes/super_metroid/refs/MapRandomizer/rust/data/presets/skill-assumptions/``
(with an embedded catalog fallback when ``refs/MapRandomizer`` is absent).
"""

from __future__ import annotations

import heapq
import json
import math
import os
import re
from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np

from super_metroid.paths import FULL_ROOM_GRAPH_PATH, GAME_DIR, MAPS_DIR

SM_JSON_DATA_DIR = GAME_DIR / "refs" / "sm-json-data"
TECH_CATALOG_PATH = MAPS_DIR / "maprando_tech_catalog.json"
MAPRANDO_PRESETS_DIR = (
    GAME_DIR / "refs" / "MapRandomizer" / "rust" / "data" / "presets" / "skill-assumptions"
)
VALID_PRESETS: tuple[str, ...] = (
    "Basic",
    "Medium",
    "Hard",
    "Very Hard",
    "Expert",
    "Expert+",
    "Extreme",
    "Extreme+",
    "Insane",
    "Insane+",
)


def _build_preset_aliases() -> dict[str, str]:
    aliases: dict[str, str] = {}
    for preset in VALID_PRESETS:
        low = preset.lower()
        slug = low.replace(" ", "_").replace("+", "_plus")
        compact = low.replace(" ", "").replace("+", "plus")
        for key in (low, slug, compact, low.replace(" ", "-"), low.replace("+", "plus")):
            aliases[key] = preset
    return aliases


_PRESET_ALIASES: dict[str, str] = _build_preset_aliases()
_PRESET_RANKS: dict[str, int] = {p: i for i, p in enumerate(VALID_PRESETS)}

# Canonical sm-json-data item & beam bitmasks (WRAM $09A4 collected_items, $09A8 collected_beams).
_ITEM_BITMASKS: tuple[tuple[int, str], ...] = (
    (0x0001, "Varia"),
    (0x0002, "SpringBall"),
    (0x0004, "Morph"),
    (0x0008, "ScrewAttack"),
    (0x0020, "Gravity"),
    (0x0100, "HiJump"),
    (0x0200, "SpaceJump"),
    (0x1000, "Bombs"),
    (0x2000, "SpeedBooster"),
    (0x4000, "Grapple"),
    (0x8000, "XRayScope"),
)

_BEAM_BITMASKS: tuple[tuple[int, str], ...] = (
    (0x0001, "Wave"),
    (0x0002, "Ice"),
    (0x0004, "Spazer"),
    (0x0008, "Plasma"),
    (0x1000, "Charge"),
)

CANONICAL_ITEMS: frozenset[str] = frozenset(
    {
        "Morph", "Bombs", "Charge", "Ice", "Wave", "Spazer", "Plasma",
        "HiJump", "SpaceJump", "SpeedBooster", "Grapple", "XRayScope",
        "Varia", "Gravity", "SpringBall", "ScrewAttack",
        "Missile", "Super", "PowerBomb", "ETank", "ReserveTank",
    }
)

_ITEM_TO_CAPABILITY: dict[str, str] = {
    "Morph": "sm:morph",
    "Bombs": "sm:bombs",
    "Missile": "sm:missiles",
    "Super": "sm:super_missiles",
    "PowerBomb": "sm:power_bombs",
    "SpaceJump": "sm:space_jump",
    "Varia": "sm:varia",
    "Gravity": "sm:gravity",
    "SpeedBooster": "sm:speed_booster",
    "Grapple": "sm:grapple",
    "Charge": "sm:charge",
    "Ice": "sm:ice",
    "Wave": "sm:wave",
    "Spazer": "sm:spazer",
    "Plasma": "sm:plasma",
    "HiJump": "sm:hi_jump",
    "SpringBall": "sm:spring_ball",
    "ScrewAttack": "sm:screw_attack",
    "XRayScope": "sm:xray",
    "ETank": "sm:etank",
    "ReserveTank": "sm:reserve_tank",
}

# Map Rando Basic settings constants (preserved for backward compatibility).
BASIC_HEAT_MARGIN_HP = 25
BASIC_RESOURCE_MULTIPLIER = 4.0
BASIC_SHINE_CHARGE_MIN_TILES = 33
_SHINESPARK_MIN_REMAINING_HP = 29

# Implicit techs always enabled across Basic, Medium, and Hard presets in MapRandomizer v123b.
_IMPLICIT_TECHS: frozenset[str] = frozenset(
    {
        "canDash",
        "canEscapeEnemyGrab",
        "canSpecialBeamAttack",
        "canStopOnADime",
        "canTrivialMidAirMorph",
        "canTrivialUseFrozenEnemies",
        "canTurnaroundSpinJump",
        "canUseEnemies",
        "canUseGrapple",
    }
)


def normalize_preset_name(preset: str | None) -> str:
    """Normalize a MapRandomizer v123b preset name (``Basic`` .. ``Insane+``), case-insensitively."""
    if preset is None:
        return "Basic"
    key = str(preset).strip().lower()
    if key in _PRESET_ALIASES:
        return _PRESET_ALIASES[key]
    raise ValueError(f"Unknown Map Rando skill preset {preset!r}; expected one of {VALID_PRESETS}")


def preset_slug(preset: str | None) -> str:
    """Return filesystem-safe slug for a preset (e.g. ``'Insane+' -> 'insane_plus'``)."""
    return normalize_preset_name(preset).lower().replace(" ", "_").replace("+", "_plus")


def preset_rank(preset: str | None) -> int:
    """Return ordered difficulty index (``0`` for ``Basic`` .. ``9`` for ``Insane+``)."""
    return _PRESET_RANKS[normalize_preset_name(preset)]


def heat_frames_to_hp(
    heat_frames: int,
    resource_multiplier: float = BASIC_RESOURCE_MULTIPLIER,
) -> int:
    """Convert regular sm-json-data ``heatFrames`` to HP drain under ``resource_multiplier``."""
    if heat_frames <= 0:
        return 0
    return math.ceil(heat_frames * float(resource_multiplier) * 0.25)


def simple_heat_frames_to_hp(heat_frames: int) -> int:
    """Convert unscaled ``simpleHeatFrames`` (elevators/cutscenes) to HP drain (0.25 HP/frame)."""
    if heat_frames <= 0:
        return 0
    return math.ceil(heat_frames * 0.25)


# Notables enabled in Map Rando Basic, Medium, and Hard presets (SNES room IDs).
_BASIC_NOTABLES: frozenset[tuple[int, str]] = frozenset(
    {
        (0xD21C, "Gravity Space Jump Climb"),  # Crab Hole
        (0xD8C5, "Reverse"),                   # Shaktool Room
    }
)

_MEDIUM_NOTABLES: frozenset[tuple[int, str]] = _BASIC_NOTABLES | frozenset(
    {
        (0x9E52, "Wall Jump to Top Right Door"),          # Green Hill Zone
        (0xADAD, "Walljump Climb Using the Kamer"),       # Double Chamber
        (0xD5A7, "Top Door Snail Step"),                  # Aqueduct
        (0xD617, "Mochtroid Ice Clip"),                   # Botwoon Hallway
        (0xD95E, "Back-Side Fight with Charge and Wave"), # Botwoon's Room
        (0xD95E, "Suitless Kill"),                        # Botwoon's Room
        (0xDA60, "Grapple Kill"),                         # Draygon's Room
    }
)

_HARD_NOTABLES: frozenset[tuple[int, str]] = _MEDIUM_NOTABLES | frozenset(
    {
        (0x92FD, "Alcatraz Escape"),                      # Parlor and Alcatraz
        (0x9F64, "Ceiling Damage Boost"),                 # Blue Brinstar Energy Tank Room
        (0x9F64, "Return Through Crumble Blocks"),        # Blue Brinstar Energy Tank Room
        (0x9BC8, "Mockball"),                             # Early Supers Room
        (0xA011, "Beetom Clip"),                          # Etecoon Energy Tank Room
        (0x9D19, "Return Through Crumble Blocks"),        # Big Pink
        (0x9D19, "Off Screen Super Block"),               # Big Pink
        (0x9E11, "Crystal Flash Clip"),                   # Mission Impossible Room
        (0xA130, "Reverse Gate Glitch"),                  # Pink Brinstar Wave Gate Room
        (0xAF72, "Gate Glitch With Farming"),             # Upper Norfair Farming Room
        (0xA923, "Reverse Spark"),                        # Crocomire Speedway
        (0xA8F8, "Top Item Frozen Sova"),                 # Crumble Shaft
        (0xAA41, "Return Through Crumble Blocks"),        # Hi Jump Energy Tank Room
        (0xB283, "Horizontal Bomb Jump"),                 # Golden Torizo's Room
        (0xB283, "Safe Spot Kill (Lenient)"),             # Golden Torizo's Room
        (0xB510, "Crystal Flash Clip"),                   # Lower Norfair Spring Ball Maze
        (0xD08A, "Suitless Green Gate Glitch"),           # Crab Gate Room
        (0xD017, "Top Left Direct Jump"),                 # Fish Tank
        (0xD055, "Shoot Down and Grab Right Item"),       # Mama Turtle Room
        (0xCEFB, "Tube Clip"),                            # Maridia Tube
        (0xD95E, "Back-Side Plasma Shield Microwave"),    # Botwoon's Room
        (0xDA2B, "Suitless Bootless Space Jump"),         # East Cactus Alley
        (0xD9FE, "Suitless HiJump Space Jump"),           # West Cactus Alley
        (0xD4EF, "Right Item Turn Around Collection"),    # West Sand Pit
        (0xD69A, "Puyo Clip"),                            # East Pants Room
        (0xDD58, "Speed Zebetite Skip"),                  # Mother Brain Room
        (0xDD58, "Ice Zebetite Skip"),                    # Mother Brain Room
        (0xDD58, "Reverse Mother Brain"),                 # Mother Brain Room
        (0xDEDE, "Dodge While Climbing"),                 # Tourian Escape Room 4
    }
)

_BASIC_PRESET_TECHS: frozenset[str] = frozenset(
    {
        "canHeatRun",
        "canMidAirMorph",
        "canWallJump",
        "canUseFrozenEnemies",
        "canShinespark",
    }
)

_MEDIUM_PRESET_TECHS: frozenset[str] = _BASIC_PRESET_TECHS | frozenset(
    {
        "canSuitlessMaridia",
        "canSpaceJumpWaterBounce",
        "canDisableEquipment",
        "canDownGrab",
        "canCrouchJump",
        "canGravityJump",
        "canSpringBallJumpMidAir",
        "canCarefulJump",
        "canPreciseWallJump",
        "canConsecutiveWallJump",
        "canBombHorizontally",
        "canIBJ",
        "canSpeedyJump",
        "canHorizontalShinespark",
        "canShinechargeMovement",
        "canMidairShinespark",
        "canAwakenZebes",
    }
)

_HARD_PRESET_TECHS: frozenset[str] = _MEDIUM_PRESET_TECHS | frozenset(
    {
        "canSuitlessLavaDive",
        "canSunkenTileWideWallClimb",
        "canCrossRoomJumpIntoWater",
        "canPlayInSand",
        "canManageReserves",
        "canMoonwalk",
        "canResetFallSpeed",
        "canWallJumpInstantMorph",
        "canLateralMidAirMorph",
        "canMockball",
        "canTwoTileSqueeze",
        "canBufferedMomentumConservingTurnaround",
        "canPreciseGrapple",
        "canMorphTurnaround",
        "canUseIFrames",
        "canTrickySpringBallJump",
        "canTrickyWallJump",
        "canLongIBJ",
        "canJumpIntoIBJ",
        "canPowerBombMidIBJ",
        "canSnailClimb",
        "canNeutralDamageBoost",
        "canMochtroidIceClimb",
        "canTrickyUseFrozenEnemies",
        "canDodgeWhileShooting",
        "canHitbox",
        "canPseudoScrew",
        "canOffScreenSuperShot",
        "canGateGlitch",
        "canHeroShot",
        "canHyperGateShot",
        "canHorizontalMidairShinespark",
        "canWaterShineCharge",
        "canXRayWaitForIFrames",
        "canXRayStandUp",
        "canCeilingClip",
        "canXRayCeilingClip",
        "canCrystalFlash",
        "canCameraManip",
    }
)

_VERY_HARD_PRESET_TECHS: frozenset[str] = _HARD_PRESET_TECHS | frozenset(
    {
        "can4HighMidAirMorph", "canAutoCancelWeapon", "canBlueSpaceJump",
        "canBombJumpWaterEscape", "canBounceBall", "canCWJ", "canCrumbleJump",
        "canDownBack", "canEscapeSand", "canFlatleyJump", "canHeatedCrystalFlash",
        "canHorizontalDamageBoost", "canKago", "canManipulateMellas", "canMetroidAvoid",
        "canMidairWiggle", "canMomentumConservingTurnaround", "canMoonfall",
        "canPartialFloorClip", "canPrepareForNextRoom", "canQuickDrop",
        "canRefillStation10PowerBombCrystalFlash", "canSamusEaterStandUp",
        "canShinechargeMovementComplex", "canSidePlatformCrossRoomJump", "canSpeedball",
        "canSpringBallBombJump", "canSpringBallBounce", "canSpringwall",
        "canStationarySpinJump", "canStutterWaterShineCharge", "canTemporaryBlue",
        "canTrickyJump", "canTunnelCrawl", "canTurnaroundAimCancel", "canUseSpeedEchoes",
        "canWallJumpWithCharge", "canXRayClimb", "canXRayTurnaround",
    }
)

_EXPERT_PRESET_TECHS: frozenset[str] = _VERY_HARD_PRESET_TECHS | frozenset(
    {
        "can10PowerBombCrystalFlash", "can3HighWallMidAirMorph", "canBabyMetroidAvoid",
        "canChainTemporaryBlue", "canDoubleSpringBallJumpMidAir", "canFarmWhileShooting",
        "canFastWallJumpClimb", "canGrappleJump", "canHBJ", "canJumpIntoRespawningBlock",
        "canMomentumConservingMorph", "canPauseAbuse", "canPreciseCeilingClip",
        "canPreciseSpaceJump", "canPreciseStutterWaterShineCharge", "canRJump", "canRMode",
        "canRightSideDoorStuck", "canShinechargeMovementTricky", "canSlowShortCharge",
        "canSpaceJumpSpringBallWaterEscape", "canSpaceJumpWaterEscape", "canSpringFling",
        "canStationaryLateralMidAirMorph", "canTrickyDashJump", "canTrickyDodgeEnemies",
        "canTrickySpringBallBounce", "canUsePowerBombLag", "canWallJumpBombBoost",
    }
)

_EXPERT_PLUS_PRESET_TECHS: frozenset[str] = _EXPERT_PRESET_TECHS | frozenset(
    {
        "canBombIntoCrystalFlashClip", "canCarryBlueSuit", "canCarryFlashSuit",
        "canControlShinesparkEnd", "canCrazyCrabClimb", "canCrystalSpark",
        "canDeepTransition", "canDoubleBombJump", "canEnemyExtendRunway", "canGMode",
        "canGrappleBombHang", "canGrappleTeleport", "canLongXRayClimb",
        "canPreciseReserveRefill", "canRModeCrystalFlashInterrupt",
        "canRModeSparkInterrupt", "canSandGrappleBoost", "canShinesparkSlopeClip",
        "canSkipDoorLock", "canSpikeSuit", "canUnmorphBombBoost", "canXMode",
        "canXRayCancelShinecharge",
    }
)

_EXTREME_PRESET_TECHS: frozenset[str] = _EXPERT_PLUS_PRESET_TECHS | frozenset(
    {
        "canArtificialMorph", "canBePatient", "canBlueSuitGModeSetup",
        "canBlueSuitSpikeJump", "canBombAboveIBJ", "canComplexCarryFlashSuit",
        "canComplexGMode", "canEnemyStuckMoonfall", "canFrozenEnemyGrappleHang",
        "canGModeImmobile", "canGModeXRayClimb", "canGrappleClip",
        "canHeated10PowerBombCrystalFlash", "canInsaneJump", "canInsaneWallJump",
        "canJumpIntoCrystalFlashClip", "canOffScreenMovement", "canPatientSpikeSuit",
        "canPowerBombItemOverloadPLMs", "canPreciseGrappleJump", "canRModeStandupClip",
        "canRemoteAcquire", "canReserveTriggerBufferXRay",
        "canRightSideDoorStuckFromWater", "canSandBombBoost", "canSandfallBounce",
        "canShinesparkDeepStuck", "canSpeedKeep", "canStaggeredIBJ",
        "canUnderwaterCrystalSpark", "canUnderwaterWallJump", "canUnmorphGrappleHang",
        "canUpwardGModeSetup", "canWallIceClip", "canXModeBlueSuit", "canXModeMovement",
    }
)

_EXTREME_PLUS_PRESET_TECHS: frozenset[str] = _EXTREME_PRESET_TECHS | frozenset(
    {
        "canBeLucky", "canComplexRModeCrystalFlashInterrupt", "canCrouchGateClip",
        "canDiagonalBombJump", "canDoubleXModeBlueSuit", "canGrappleTeleportWallEscape",
        "canHeatedGMode", "canHighPixelCeilingClip", "canMoondance",
        "canPauseRemorphTemporaryBlue", "canRModePauseAbuseSparkInterrupt",
        "canReserveDoubleDamageBoost", "canSamusEaterTeleport",
        "canTrickyEnemyExtendRunway", "canTrickySpikeSuit",
        "canUnderwaterBombIntoSpringBallJump", "canUseFlashSuitInitialSpark",
    }
)

_INSANE_PRESET_TECHS: frozenset[str] = _EXTREME_PLUS_PRESET_TECHS | frozenset(
    {
        "canBeVeryPatient", "canCount", "canDoorTransitionXMode", "canDownwardGModeSetup",
        "canElevatorCrystalFlash", "canInsaneMidAirMorph", "canLongChainTemporaryBlue",
        "canLongUnderwaterWallJump", "canSlopeSpark", "canSlopeXMode", "canSuperjump",
        "canTrickyCarryFlashSuit", "canTrickyGMode", "canTrickyGrappleJump",
        "canTrickyRModeCrystalFlashInterrupt", "canXModeSpikeSuit",
    }
)

_INSANE_PLUS_PRESET_TECHS: frozenset[str] = _INSANE_PRESET_TECHS | frozenset(
    {
        "canBeVeryLucky", "canBombGrappleJump", "canBootless2WideUWJ",
        "canCeilingBombJump", "canExtendedMoondance", "canFreeFallClip",
        "canRModeKnockbackSpark", "canRightSideDashlessDoorStuck",
        "canRiskySpikeSuit", "canSuperSink",
    }
)


@dataclass(frozen=True)
class SkillPresetConfig:
    """MapRandomizer v123b skill-assumption preset parameters (Basic .. Insane+)."""

    preset: str = "Basic"
    resource_multiplier: float = 4.0
    shinespark_tiles: float = 33.0
    heated_shinespark_tiles: float = 33.0
    speed_ball_tiles: float = 65.0
    shinecharge_leniency_frames: int = 120
    farm_time_limit: float = 90.0
    gate_glitch_leniency: int = 14
    door_stuck_leniency: int = 2
    bomb_into_cf_leniency: int = 5
    jump_into_cf_leniency: int = 9
    flash_suit_distance: int = 5
    blue_suit_distance: int = 7
    spike_suit_leniency: int = 15
    spike_xmode_leniency: int = 2
    spike_speed_keep_leniency: int = 4
    elevator_cf_leniency: int = 8
    crystal_spark_leniency: int = 14
    escape_timer_multiplier: float = 3.6
    phantoon_proficiency: float = 0.0
    draygon_proficiency: float = 0.0
    ridley_proficiency: float = 0.0
    botwoon_proficiency: float = 0.0
    mother_brain_proficiency: float = 0.0
    enabled_techs: frozenset[str] = _BASIC_PRESET_TECHS
    enabled_notables: frozenset[tuple[int, str]] = _BASIC_NOTABLES
    enabled_notables_mr: frozenset[tuple[int, str]] = frozenset()

    @property
    def heat_margin_hp(self) -> int:
        return max(10, math.ceil(25 * self.resource_multiplier * 0.25))

    @property
    def heated_speed_ball_tiles(self) -> float:
        return self.speed_ball_tiles + (self.heated_shinespark_tiles - self.shinespark_tiles)

    @property
    def max_shinecharge_frames(self) -> int:
        return max(0, 180 - int(self.shinecharge_leniency_frames))

    def heat_frames_to_hp(self, heat_frames: int) -> int:
        return heat_frames_to_hp(heat_frames, self.resource_multiplier)

    def boss_proficiency(self, boss: str | int) -> float:
        key = boss if isinstance(boss, int) else str(boss).strip().lower()
        mapping: dict[Any, float] = {
            "phantoon": self.phantoon_proficiency,
            0xCD13: self.phantoon_proficiency,
            "draygon": self.draygon_proficiency,
            0xDA60: self.draygon_proficiency,
            "ridley": self.ridley_proficiency,
            0xB32E: self.ridley_proficiency,
            "botwoon": self.botwoon_proficiency,
            "botwoon 1": self.botwoon_proficiency,
            "botwoon 2": self.botwoon_proficiency,
            0xD95E: self.botwoon_proficiency,
            "mother_brain": self.mother_brain_proficiency,
            "mother brain": self.mother_brain_proficiency,
            "mother brain 2": self.mother_brain_proficiency,
            0xDD58: self.mother_brain_proficiency,
        }
        return float(mapping.get(key, 0.0))


_EMBEDDED_PRESETS: dict[str, SkillPresetConfig] = {
    "Basic": SkillPresetConfig(
        preset="Basic",
        resource_multiplier=4.0,
        shinespark_tiles=33.0,
        heated_shinespark_tiles=33.0,
        speed_ball_tiles=65.0,
        shinecharge_leniency_frames=120,
        escape_timer_multiplier=3.6,
        phantoon_proficiency=0.0,
        draygon_proficiency=0.0,
        ridley_proficiency=0.0,
        botwoon_proficiency=0.0,
        mother_brain_proficiency=0.0,
        enabled_techs=_BASIC_PRESET_TECHS,
        enabled_notables=_BASIC_NOTABLES,
    ),
    "Medium": SkillPresetConfig(
        preset="Medium",
        resource_multiplier=2.5,
        shinespark_tiles=25.0,
        heated_shinespark_tiles=29.0,
        speed_ball_tiles=50.0,
        shinecharge_leniency_frames=90,
        escape_timer_multiplier=2.0,
        phantoon_proficiency=0.3,
        draygon_proficiency=0.3,
        ridley_proficiency=0.15,
        botwoon_proficiency=0.15,
        mother_brain_proficiency=0.3,
        enabled_techs=_MEDIUM_PRESET_TECHS,
        enabled_notables=_MEDIUM_NOTABLES,
    ),
    "Hard": SkillPresetConfig(
        preset="Hard",
        resource_multiplier=1.75,
        shinespark_tiles=20.0,
        heated_shinespark_tiles=24.0,
        speed_ball_tiles=35.0,
        shinecharge_leniency_frames=60,
        escape_timer_multiplier=1.6,
        phantoon_proficiency=0.5,
        draygon_proficiency=0.5,
        ridley_proficiency=0.3,
        botwoon_proficiency=0.3,
        mother_brain_proficiency=0.5,
        enabled_techs=_HARD_PRESET_TECHS,
        enabled_notables=_HARD_NOTABLES,
    ),
    "Very Hard": SkillPresetConfig(
        preset="Very Hard",
        resource_multiplier=1.3,
        shinespark_tiles=16.0,
        heated_shinespark_tiles=18.0,
        speed_ball_tiles=24.0,
        shinecharge_leniency_frames=30,
        farm_time_limit=90.0,
        gate_glitch_leniency=7,
        door_stuck_leniency=10,
        bomb_into_cf_leniency=5,
        jump_into_cf_leniency=9,
        flash_suit_distance=5,
        blue_suit_distance=7,
        spike_suit_leniency=15,
        spike_xmode_leniency=2,
        spike_speed_keep_leniency=4,
        elevator_cf_leniency=8,
        crystal_spark_leniency=14,
        escape_timer_multiplier=1.4,
        phantoon_proficiency=0.7,
        draygon_proficiency=0.7,
        ridley_proficiency=0.5,
        botwoon_proficiency=0.5,
        mother_brain_proficiency=0.7,
        enabled_techs=_VERY_HARD_PRESET_TECHS,
        enabled_notables=_HARD_NOTABLES,
    ),
    "Expert": SkillPresetConfig(
        preset="Expert",
        resource_multiplier=1.2,
        shinespark_tiles=15.0,
        heated_shinespark_tiles=16.0,
        speed_ball_tiles=20.0,
        shinecharge_leniency_frames=15,
        farm_time_limit=120.0,
        gate_glitch_leniency=3,
        door_stuck_leniency=3,
        bomb_into_cf_leniency=5,
        jump_into_cf_leniency=9,
        flash_suit_distance=5,
        blue_suit_distance=7,
        spike_suit_leniency=15,
        spike_xmode_leniency=2,
        spike_speed_keep_leniency=4,
        elevator_cf_leniency=8,
        crystal_spark_leniency=14,
        escape_timer_multiplier=1.25,
        phantoon_proficiency=1.0,
        draygon_proficiency=0.8,
        ridley_proficiency=0.825,
        botwoon_proficiency=0.78,
        mother_brain_proficiency=1.0,
        enabled_techs=_EXPERT_PRESET_TECHS,
        enabled_notables=_HARD_NOTABLES,
    ),
    "Expert+": SkillPresetConfig(
        preset="Expert+",
        resource_multiplier=1.15,
        shinespark_tiles=15.0,
        heated_shinespark_tiles=16.0,
        speed_ball_tiles=20.0,
        shinecharge_leniency_frames=15,
        farm_time_limit=120.0,
        gate_glitch_leniency=2,
        door_stuck_leniency=2,
        bomb_into_cf_leniency=5,
        jump_into_cf_leniency=9,
        flash_suit_distance=5,
        blue_suit_distance=7,
        spike_suit_leniency=15,
        spike_xmode_leniency=2,
        spike_speed_keep_leniency=4,
        elevator_cf_leniency=8,
        crystal_spark_leniency=14,
        escape_timer_multiplier=1.2,
        phantoon_proficiency=1.0,
        draygon_proficiency=0.85,
        ridley_proficiency=0.825,
        botwoon_proficiency=0.9,
        mother_brain_proficiency=1.0,
        enabled_techs=_EXPERT_PLUS_PRESET_TECHS,
        enabled_notables=_HARD_NOTABLES,
    ),
    "Extreme": SkillPresetConfig(
        preset="Extreme",
        resource_multiplier=1.1,
        shinespark_tiles=14.0,
        heated_shinespark_tiles=15.0,
        speed_ball_tiles=17.0,
        shinecharge_leniency_frames=5,
        farm_time_limit=180.0,
        gate_glitch_leniency=1,
        door_stuck_leniency=1,
        bomb_into_cf_leniency=3,
        jump_into_cf_leniency=9,
        flash_suit_distance=255,
        blue_suit_distance=255,
        spike_suit_leniency=5,
        spike_xmode_leniency=2,
        spike_speed_keep_leniency=4,
        elevator_cf_leniency=8,
        crystal_spark_leniency=9,
        escape_timer_multiplier=1.15,
        phantoon_proficiency=1.0,
        draygon_proficiency=0.9,
        ridley_proficiency=0.9,
        botwoon_proficiency=1.0,
        mother_brain_proficiency=1.0,
        enabled_techs=_EXTREME_PRESET_TECHS,
        enabled_notables=_HARD_NOTABLES,
    ),
    "Extreme+": SkillPresetConfig(
        preset="Extreme+",
        resource_multiplier=1.05,
        shinespark_tiles=14.0,
        heated_shinespark_tiles=15.0,
        speed_ball_tiles=17.0,
        shinecharge_leniency_frames=5,
        farm_time_limit=180.0,
        gate_glitch_leniency=1,
        door_stuck_leniency=1,
        bomb_into_cf_leniency=2,
        jump_into_cf_leniency=6,
        flash_suit_distance=255,
        blue_suit_distance=255,
        spike_suit_leniency=2,
        spike_xmode_leniency=1,
        spike_speed_keep_leniency=2,
        elevator_cf_leniency=8,
        crystal_spark_leniency=4,
        escape_timer_multiplier=1.1,
        phantoon_proficiency=1.0,
        draygon_proficiency=0.95,
        ridley_proficiency=0.9,
        botwoon_proficiency=1.0,
        mother_brain_proficiency=1.0,
        enabled_techs=_EXTREME_PLUS_PRESET_TECHS,
        enabled_notables=_HARD_NOTABLES,
    ),
    "Insane": SkillPresetConfig(
        preset="Insane",
        resource_multiplier=1.0,
        shinespark_tiles=13.0,
        heated_shinespark_tiles=14.0,
        speed_ball_tiles=15.0,
        shinecharge_leniency_frames=0,
        farm_time_limit=240.0,
        gate_glitch_leniency=0,
        door_stuck_leniency=0,
        bomb_into_cf_leniency=1,
        jump_into_cf_leniency=4,
        flash_suit_distance=255,
        blue_suit_distance=255,
        spike_suit_leniency=0,
        spike_xmode_leniency=0,
        spike_speed_keep_leniency=1,
        elevator_cf_leniency=4,
        crystal_spark_leniency=2,
        escape_timer_multiplier=1.06,
        phantoon_proficiency=1.0,
        draygon_proficiency=1.0,
        ridley_proficiency=1.0,
        botwoon_proficiency=1.0,
        mother_brain_proficiency=1.0,
        enabled_techs=_INSANE_PRESET_TECHS,
        enabled_notables=_HARD_NOTABLES,
    ),
    "Insane+": SkillPresetConfig(
        preset="Insane+",
        resource_multiplier=1.0,
        shinespark_tiles=13.0,
        heated_shinespark_tiles=14.0,
        speed_ball_tiles=15.0,
        shinecharge_leniency_frames=0,
        farm_time_limit=240.0,
        gate_glitch_leniency=0,
        door_stuck_leniency=0,
        bomb_into_cf_leniency=1,
        jump_into_cf_leniency=2,
        flash_suit_distance=255,
        blue_suit_distance=255,
        spike_suit_leniency=0,
        spike_xmode_leniency=0,
        spike_speed_keep_leniency=0,
        elevator_cf_leniency=2,
        crystal_spark_leniency=1,
        escape_timer_multiplier=1.03,
        phantoon_proficiency=1.0,
        draygon_proficiency=1.0,
        ridley_proficiency=1.0,
        botwoon_proficiency=1.0,
        mother_brain_proficiency=1.0,
        enabled_techs=_INSANE_PLUS_PRESET_TECHS,
        enabled_notables=_HARD_NOTABLES,
    ),
}


def load_skill_preset(
    preset: str = "Basic",
    *,
    preset_dir: Path | None = None,
) -> SkillPresetConfig:
    """Load MapRandomizer v123b skill-assumption preset from local JSON with embedded fallback."""
    canonical = normalize_preset_name(preset)
    fallback = _EMBEDDED_PRESETS[canonical]
    base_dir = Path(preset_dir) if preset_dir is not None else MAPRANDO_PRESETS_DIR
    json_path = base_dir / f"{canonical}.json"
    if not json_path.is_file():
        return fallback

    data = json.loads(json_path.read_text(encoding="utf-8"))
    techs = frozenset(
        str(t["name"]) for t in (data.get("tech_settings") or ()) if t.get("enabled")
    )
    notables_mr = frozenset(
        (int(n["room_id"]), str(n["notable_name"]))
        for n in (data.get("notable_settings") or ())
        if n.get("enabled")
    )
    return SkillPresetConfig(
        preset=canonical,
        resource_multiplier=float(data.get("resource_multiplier", fallback.resource_multiplier)),
        shinespark_tiles=float(data.get("shinespark_tiles", fallback.shinespark_tiles)),
        heated_shinespark_tiles=float(data.get("heated_shinespark_tiles", fallback.heated_shinespark_tiles)),
        speed_ball_tiles=float(data.get("speed_ball_tiles", fallback.speed_ball_tiles)),
        shinecharge_leniency_frames=int(data.get("shinecharge_leniency_frames", fallback.shinecharge_leniency_frames)),
        farm_time_limit=float(data.get("farm_time_limit", fallback.farm_time_limit)),
        gate_glitch_leniency=int(data.get("gate_glitch_leniency", fallback.gate_glitch_leniency)),
        door_stuck_leniency=int(data.get("door_stuck_leniency", fallback.door_stuck_leniency)),
        bomb_into_cf_leniency=int(data.get("bomb_into_cf_leniency", fallback.bomb_into_cf_leniency)),
        jump_into_cf_leniency=int(data.get("jump_into_cf_leniency", fallback.jump_into_cf_leniency)),
        flash_suit_distance=int(data.get("flash_suit_distance", fallback.flash_suit_distance)),
        blue_suit_distance=int(data.get("blue_suit_distance", fallback.blue_suit_distance)),
        spike_suit_leniency=int(data.get("spike_suit_leniency", fallback.spike_suit_leniency)),
        spike_xmode_leniency=int(data.get("spike_xmode_leniency", fallback.spike_xmode_leniency)),
        spike_speed_keep_leniency=int(data.get("spike_speed_keep_leniency", fallback.spike_speed_keep_leniency)),
        elevator_cf_leniency=int(data.get("elevator_cf_leniency", fallback.elevator_cf_leniency)),
        crystal_spark_leniency=int(data.get("crystal_spark_leniency", fallback.crystal_spark_leniency)),
        escape_timer_multiplier=float(data.get("escape_timer_multiplier", fallback.escape_timer_multiplier)),
        phantoon_proficiency=float(data.get("phantoon_proficiency", fallback.phantoon_proficiency)),
        draygon_proficiency=float(data.get("draygon_proficiency", fallback.draygon_proficiency)),
        ridley_proficiency=float(data.get("ridley_proficiency", fallback.ridley_proficiency)),
        botwoon_proficiency=float(data.get("botwoon_proficiency", fallback.botwoon_proficiency)),
        mother_brain_proficiency=float(data.get("mother_brain_proficiency", fallback.mother_brain_proficiency)),
        enabled_techs=techs if techs else fallback.enabled_techs,
        enabled_notables=fallback.enabled_notables,
        enabled_notables_mr=notables_mr,
    )

# Maximum cross-room runway distance currently delivered by skills.leave_door_with_runway
# (<= 120 px = 7.5 tiles backup, non-SpeedBooster). Covers short comeInRunning strats
# (e.g. The Moat / Main Hall at 3.0 tiles) while preventing planners from scheduling
# unexecutable multi-screen blue-speed cross-room runs (>= 9..31 tiles) from stationary rooms.
EXECUTABLE_LEAVE_RUNWAY_MAX_TILES = 7.5

# Map Rando overrides for randomizer-dependent sm-json-data helpers
# (matching upstream MapRandomizer/sm-json-data/helpers.json + Basic v123 QoL settings):
# - Gravity Suit does NOT protect against heat (only Varia does) and does NOT alone grant
#   full lava immunity or 75% enemy damage reduction (both Varia and Gravity are required).
# - Mt. Everest / Main Street morph tunnel doorway is expanded to normal height.
# - remove_climb_lava, fast_elevators, acid_chozo, and all_items_spawn are enabled in Basic v123.
_MAPRANDO_HELPER_OVERRIDES: dict[str, list[Any]] = {
    "h_heatProof": ["Varia"],
    "h_heatResistant": ["Varia"],
    "h_lavaProof": ["Varia", "Gravity"],
    "h_fullEnemyDamageReduction": ["Varia", "Gravity"],
    "h_EverestMorphTunnelExpanded": [],
    "h_ClimbWithoutLava": [],
    "h_MainHallElevatorFrames": [{"simpleHeatFrames": 188}],
    "h_LowerNorfairElevatorDownwardFrames": [{"simpleHeatFrames": 30}],
    "h_LowerNorfairElevatorUpwardFrames": [{"simpleHeatFrames": 48}],
    "h_activateAcidChozo": [],
    "h_activateBombTorizo": [],
    "h_allItemsSpawned": [],
    "h_ShaktoolVanillaFlag": ["never"],
    "h_ShaktoolSymmetricFlag": [],
    "h_ShaktoolCameraFix": [],
}

# Vanilla sm-json-data boss-gated gray locks removed by Map Rando on non-boss rooms.
_MAPRANDO_UNLOCKED_DOOR_NODES: frozenset[tuple[int, int]] = frozenset(
    {
        (0x975C, 1),  # Pit Room Left (vanilla Morph+Missile Zebes-awake lock removed in Map Rando)
        (0xA471, 2),  # Warehouse Zeela Room Bottom Left (vanilla Kraid gray lock)
        (0xCA52, 1),  # Attic Left (vanilla Phantoon lock)
        (0xCA52, 2),  # Attic Bottom (vanilla Phantoon lock)
        (0xCA52, 3),  # Attic Right (vanilla Phantoon lock)
        (0xCAF6, 3),  # Wrecked Ship Main Shaft Bottom Left (vanilla Phantoon lock)
        (0xCAF6, 5),  # Wrecked Ship Main Shaft Middle Right (vanilla Phantoon lock)
        (0xD340, 4),  # Plasma Spark Room Top Right (vanilla Draygon lock)
        (0xD5EC, 2),  # Butterfly Room Right (vanilla Draygon lock)
        (0xD913, 1),  # Halfie Climb Room Top Left (vanilla Draygon lock)
        (0xDAE1, 1),  # Metroid Room 1 Left (vanilla killEnemies gray lock removed in Map Rando)
        (0xDB31, 2),  # Metroid Room 2 Bottom Right (vanilla killEnemies gray lock)
        (0xDB7D, 2),  # Metroid Room 3 Right (vanilla killEnemies gray lock)
        (0xDBCD, 2),  # Metroid Room 4 Bottom (vanilla killEnemies gray lock)
        (0xDE4D, 1),  # Tourian Escape Room 1 Right (vanilla closedWall -> normal randomized door)
    }
)

_ADVANCED_REQ_KEYS: frozenset[str] = frozenset(
    {
        "haveBlueSuit", "useFlashSuit", "gainBlueSuit", "gainFlashSuit",
        "blueSuitShinecharge",
    }
)

_ENTRANCE_CONDITION_METADATA_KEYS: frozenset[str] = frozenset(
    {"comesThroughToilet", "comesInHeated"}
)

_SUPPORTED_CROSS_ROOM_EXITS: frozenset[str] = frozenset(
    {
        "leaveWithRunway",
        "leaveWithSpark",
        "leaveShinecharged",
        "leaveWithMockball",
        "leaveSpinning",
        "leaveSpaceJumping",
        "leaveWithPlatformBelow",
        "leaveWithDoorFrameBelow",
        "leaveWithGrappleSwing",
        "leaveWithIFrames",
        "leaveWithDamage",
        "leaveWithKnockback",
        "leaveWithTemporaryBlue",
        "leaveWithSpringBallBounce",
        "leaveWithStoredFallSpeed",
        "leaveWithSidePlatform",
        "leaveWithGMode",
        "leaveWithGModeSetup",
        "leaveWithGrappleJump",
        "leaveWithGrappleTeleport",
        "leaveWithSamusEaterTeleport",
        "leaveWithSuperSink",
    }
)


def _compute_runway_effective_length(
    val: Mapping[str, Any],
    *,
    length_key: str = "length",
) -> float:
    """Exact Rust ``maprando_game::compute_runway_effective_length`` formula."""
    length = float(val.get(length_key, 0.0) or 0.0)
    open_end = float(val["openEnd"]) if ("openEnd" in val and val["openEnd"] is not None) else 1.0
    starting_steep_down = float(val.get("startingSteepDownTiles", 0.0) or 0.0)
    steep_up = float(val.get("steepUpTiles", 0.0) or 0.0)
    steep_down = float(val.get("steepDownTiles", 0.0) or 0.0)
    gentle_up = float(val.get("gentleUpTiles", 0.0) or 0.0)
    gentle_down = float(val.get("gentleDownTiles", 0.0) or 0.0)
    return (
        length
        - starting_steep_down
        - (9.0 / 16.0) * (1.0 - open_end)
        + (1.0 / 3.0) * steep_up
        + (1.0 / 7.0) * steep_down
        + (5.0 / 27.0) * gentle_up
        + (5.0 / 59.0) * gentle_down
    )


def _extract_main_condition(cond: Any) -> tuple[str | None, Mapping[str, Any]]:
    """Extract the primary entrance/exit condition key and dict payload."""
    if not isinstance(cond, Mapping) or not cond:
        return None, {}
    for k, v in cond.items():
        if k in _ENTRANCE_CONDITION_METADATA_KEYS:
            continue
        return str(k), (v if isinstance(v, Mapping) else {})
    return None, {}


def _entrance_required_techs(
    ec_name: str | None,
    ec_val: Mapping[str, Any],
    *,
    door_orientation: str | None = None,
) -> tuple[str, ...]:
    """Return tech prerequisites matching Rust ``difficulty.rs::get_cross_room_reqs``."""
    if not ec_name or ec_name in {
        "comeInNormally", "comeInRunning", "comeInJumping",
        "comeInGettingBlueSpeed", "comeInShinecharging",
        "comeInSpinning", "comeInBlueSpinning", "comeInWithKnockback",
        "comeInWithSpaceJumpBelow", "comeInWithPlatformBelow",
    }:
        return ()
    orient = (door_orientation or "").strip().lower()
    if ec_name in {"comeInShinecharged", "comeInShinechargedJumping"}:
        return ("canShinechargeMovement",)
    if ec_name == "comeInWithSpark":
        techs: list[str] = ["canShinespark"]
        if orient in {"left", "right"}:
            techs.append("canHorizontalShinespark")
            if str(ec_val.get("position", "")).strip().lower() == "top":
                techs.append("canMidairShinespark")
        return tuple(techs)
    if ec_name == "comeInWithBombBoost":
        return ("canBombHorizontally",)
    if ec_name == "comeInWithMockball":
        return ("canMockball",)
    if ec_name == "comeInWithIFrames":
        return ("canUseIFrames",)
    if ec_name == "comeInWithWallJumpBelow":
        return ("canWallJump",)
    if ec_name == "comeInWithGrappleSwing":
        return ("canPreciseGrapple",)
    if ec_name == "comeInSpeedballing":
        return ("canSpeedball",)
    if ec_name in {"comeInStutterShinecharging", "comeInStutterGettingBlueSpeed", "comeInStutterWaterShinecharging"}:
        return ("canStutterWaterShineCharge",)
    if ec_name == "comeInWithDoorStuckSetup":
        return (
            ("canStationarySpinJump", "canRightSideDoorStuck")
            if orient == "right"
            else ("canStationarySpinJump",)
        )
    if ec_name == "comeInWithStoredFallSpeed":
        fall = int(ec_val.get("fallSpeedInTiles", 1) or 1)
        return ("canMoondance", "canExtendedMoondance") if fall == 2 else ("canMoondance",)
    if ec_name == "comeInWithTemporaryBlue":
        return ("canTemporaryBlue",)
    if ec_name in {"comeInWithSpringBallBounce", "comeInWithBlueSpringBallBounce"}:
        return ("canSpringBallBounce",)
    if ec_name in {"comeInSpaceJumping", "comeInBlueSpaceJumping", "comeInWithSidePlatform"}:
        return ("canSidePlatformCrossRoomJump",)
    if ec_name == "comeInWithDamageBoost":
        return ("canHorizontalDamageBoost",)
    if ec_name == "comeInWithRMode":
        return ("canRMode",)
    if ec_name == "comeInWithXMode":
        return ("canDoorTransitionXMode",)
    if ec_name == "comeInWithGMode":
        return ("canGMode",)
    if ec_name == "comeInWithGrappleJump":
        return ("canGrappleJump",)
    if ec_name == "comeInWithGrappleTeleport":
        return ("canGrappleTeleport",)
    if ec_name == "comeInWithSamusEaterTeleport":
        return ("canSamusEaterTeleport",)
    if ec_name == "comeInWithSuperSink":
        return ("canSuperSink",)
    return (f"entrance:{ec_name}",)


def _exit_required_techs(
    xc_name: str | None,
    xc_val: Mapping[str, Any],
    *,
    door_orientation: str | None = None,
) -> tuple[str, ...]:
    """Return exit-condition tech prerequisites matching Rust ``difficulty.rs``."""
    if not xc_name or xc_name in {
        "leaveNormally", "leaveWithRunway", "leaveSpinning", "leaveSpaceJumping",
        "leaveWithStoredFallSpeed", "leaveWithDamage", "leaveWithKnockback",
        "leaveWithIFrames", "leaveWithDoorFrameBelow", "leaveWithPlatformBelow",
    }:
        return ()
    orient = (door_orientation or "").strip().lower()
    if xc_name == "leaveShinecharged":
        return ("canShinechargeMovement",)
    if xc_name == "leaveWithSpark":
        techs: list[str] = ["canShinespark"]
        if orient in {"left", "right"}:
            techs.append("canHorizontalShinespark")
            if str(xc_val.get("position", "")).strip().lower() == "top":
                techs.append("canHorizontalMidairShinespark")
        return tuple(techs)
    if xc_name == "leaveWithMockball":
        return ("canMockball",)
    if xc_name == "leaveWithTemporaryBlue":
        return ("canTemporaryBlue",)
    if xc_name == "leaveWithSpringBallBounce":
        return ("canSpringBallBounce",)
    if xc_name == "leaveWithDamageBoost":
        return ("canHorizontalDamageBoost",)
    if xc_name == "leaveWithXModeSetup":
        return ("canDoorTransitionXMode",)
    if xc_name in {"leaveWithGMode", "leaveWithGModeSetup"}:
        return ("canGMode",)
    if xc_name == "leaveWithSidePlatform":
        return ("canSidePlatformCrossRoomJump",)
    if xc_name == "leaveWithGrappleSwing":
        return ("canPreciseGrapple",)
    if xc_name == "leaveWithGrappleJump":
        return ("canGrappleJump",)
    if xc_name == "leaveWithGrappleTeleport":
        return ("canGrappleTeleport",)
    if xc_name == "leaveWithSamusEaterTeleport":
        return ("canSamusEaterTeleport",)
    if xc_name == "leaveWithSuperSink":
        return ("canSuperSink",)
    return (f"exit:{xc_name}",)

_DOOR_NODE_TYPES: frozenset[str] = frozenset({"door", "exit", "entrance"})
_AMMO_TYPES: tuple[str, ...] = ("Missile", "Super", "PowerBomb")
_CAMEL_RE = re.compile(r"(?<!^)(?=[A-Z])")


def _flag_to_capability(flag_name: str) -> str:
    stem = flag_name[2:] if flag_name.startswith("f_") else flag_name
    return f"sm:flag_{_CAMEL_RE.sub('_', stem).lower()}"


def _parse_hex_or_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        return int(text, 16) if text.lower().startswith("0x") else int(text)
    return None


@dataclass(frozen=True)
class InventorySnapshot:
    """Canonical Super Metroid inventory, ammo, energy, and event-flag snapshot."""

    items: frozenset[str] = frozenset()
    flags: frozenset[str] = frozenset()
    energy: int = 99
    max_energy: int = 99
    reserve_energy: int = 0
    missiles: int = 0
    max_missiles: int = 0
    supers: int = 0
    max_supers: int = 0
    power_bombs: int = 0
    max_power_bombs: int = 0

    @property
    def effective_energy(self) -> int:
        return int(self.energy) + int(self.reserve_energy)

    def available_ammo(self, ammo_type: str) -> int:
        if ammo_type == "Missile":
            return int(self.missiles) if self.max_missiles > 0 else (5 if "Missile" in self.items else int(self.missiles))
        if ammo_type == "Super":
            return int(self.supers) if self.max_supers > 0 else (5 if "Super" in self.items else int(self.supers))
        if ammo_type == "PowerBomb":
            return int(self.power_bombs) if self.max_power_bombs > 0 else (5 if "PowerBomb" in self.items else int(self.power_bombs))
        return 0

    def max_ammo(self, ammo_type: str) -> int:
        if ammo_type == "Missile":
            return self.max_missiles if self.max_missiles > 0 else (5 if "Missile" in self.items else 0)
        if ammo_type == "Super":
            return self.max_supers if self.max_supers > 0 else (5 if "Super" in self.items else 0)
        if ammo_type == "PowerBomb":
            return self.max_power_bombs if self.max_power_bombs > 0 else (5 if "PowerBomb" in self.items else 0)
        return 0

    @classmethod
    def from_state(cls, state: Any, *, flags: Iterable[str] = ()) -> InventorySnapshot:
        collected_items = int(getattr(state, "collected_items", 0))
        collected_beams = int(getattr(state, "collected_beams", 0))
        health = int(getattr(state, "health", 99))
        max_health = int(getattr(state, "max_health", 99))
        reserve_health = int(getattr(state, "reserve_health", 0))
        max_reserve_health = int(getattr(state, "max_reserve_health", 0))
        missiles = int(getattr(state, "missiles", 0))
        max_missiles = int(getattr(state, "max_missiles", 0))
        super_missiles = int(getattr(state, "super_missiles", 0))
        max_super_missiles = int(getattr(state, "max_super_missiles", 0))
        power_bombs = int(getattr(state, "power_bombs", 0))
        max_power_bombs = int(getattr(state, "max_power_bombs", 0))

        items: set[str] = set()
        for mask, name in _ITEM_BITMASKS:
            if collected_items & mask:
                items.add(name)
        for mask, name in _BEAM_BITMASKS:
            if collected_beams & mask:
                items.add(name)
        if max_missiles > 0:
            items.add("Missile")
        if max_super_missiles > 0:
            items.add("Super")
        if max_power_bombs > 0:
            items.add("PowerBomb")
        if max_health > 99:
            items.add("ETank")
        if max_reserve_health > 0:
            items.add("ReserveTank")

        return cls(
            items=frozenset(items),
            flags=frozenset(flags),
            energy=health,
            max_energy=max_health,
            reserve_energy=reserve_health,
            missiles=missiles,
            max_missiles=max_missiles,
            supers=super_missiles,
            max_supers=max_super_missiles,
            power_bombs=power_bombs,
            max_power_bombs=max_power_bombs,
        )

    def with_item(self, item_name: str) -> InventorySnapshot:
        new_items = self.items | {item_name}
        if item_name == "Missile":
            return replace(self, items=new_items, missiles=self.missiles + 5, max_missiles=self.max_missiles + 5)
        if item_name == "Super":
            return replace(self, items=new_items, supers=self.supers + 5, max_supers=self.max_supers + 5)
        if item_name == "PowerBomb":
            return replace(self, items=new_items, power_bombs=self.power_bombs + 5, max_power_bombs=self.max_power_bombs + 5)
        if item_name == "ETank":
            new_max = self.max_energy + 100
            return replace(self, items=new_items, max_energy=new_max, energy=new_max)
        if item_name == "ReserveTank":
            return replace(self, items=new_items, reserve_energy=self.reserve_energy + 100)
        return replace(self, items=new_items)

    def with_flag(self, flag_name: str) -> InventorySnapshot:
        return replace(self, flags=self.flags | {flag_name})

    def to_capabilities(self) -> frozenset[str]:
        caps: set[str] = {_ITEM_TO_CAPABILITY[i] for i in self.items if i in _ITEM_TO_CAPABILITY}
        if self.max_missiles > 0:
            caps.add("sm:missiles")
        if self.max_supers > 0:
            caps.add("sm:super_missiles")
        if self.max_power_bombs > 0:
            caps.add("sm:power_bombs")
        if self.max_energy > 99:
            caps.add("sm:etank")
        if self.reserve_energy > 0:
            caps.add("sm:reserve_tank")
        for flag in self.flags:
            caps.add(_flag_to_capability(flag))
        return frozenset(caps)

    def spend(
        self,
        *,
        heat_frames: int = 0,
        energy_damage: int = 0,
        ammo: Mapping[str, int] | None = None,
        resource_multiplier: float = BASIC_RESOURCE_MULTIPLIER,
    ) -> InventorySnapshot:
        """Return a snapshot after spending energy and ammo (used for return-path checks)."""
        heat_hp = (
            0
            if (heat_frames <= 0 or "Varia" in self.items)
            else heat_frames_to_hp(heat_frames, resource_multiplier)
        )
        total_dmg = heat_hp + max(0, energy_damage)
        rem_energy, rem_reserve = self.energy, self.reserve_energy
        if total_dmg > 0:
            if rem_energy > total_dmg:
                rem_energy -= total_dmg
            else:
                overflow = total_dmg - max(0, rem_energy - 1)
                rem_energy = min(rem_energy, 1)
                rem_reserve = max(0, rem_reserve - overflow)
                if rem_reserve == 0 and total_dmg >= self.effective_energy:
                    rem_energy = 0

        a = ammo or {}
        return replace(
            self,
            energy=rem_energy,
            reserve_energy=rem_reserve,
            missiles=max(0, self.available_ammo("Missile") - int(a.get("Missile", 0))),
            max_missiles=self.max_ammo("Missile"),
            supers=max(0, self.available_ammo("Super") - int(a.get("Super", 0))),
            max_supers=self.max_ammo("Super"),
            power_bombs=max(0, self.available_ammo("PowerBomb") - int(a.get("PowerBomb", 0))),
            max_power_bombs=self.max_ammo("PowerBomb"),
        )


@dataclass(frozen=True)
class NodeModel:
    node_id: int
    name: str
    node_type: str
    node_sub_type: str
    door_orientation: str | None
    door_ptr: int | None
    node_address: int | None
    screen_cells: tuple[tuple[int, int], ...]
    vanilla_item: str | None
    locks: tuple[dict[str, Any], ...]
    physics: str


@dataclass(frozen=True)
class StratModel:
    strat_id: int
    name: str
    from_node: int
    to_node: int
    requires: tuple[Any, ...]
    clears_obstacles: tuple[str, ...]
    resets_obstacles: tuple[str, ...]
    unlocks_doors: tuple[dict[str, Any], ...]
    collects_items: tuple[int, ...]
    sets_flags: tuple[str, ...]
    is_basic: bool
    farm_cycle_drops: tuple[tuple[str, int], ...] = ()
    cycle_frames: int = 0
    come_in_running_min_tiles: float | None = None
    come_in_running_needs_speed: bool = False
    entrance_condition: str | None = None
    exit_condition: str | None = None
    exit_runway_tiles: float = 0.0
    entrance_techs: tuple[str, ...] = ()
    entrance_meta: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FarmSpot:
    """A logic-verified enemy farming cycle in a room (from sm-json-data ``farmCycleDrops``)."""

    room_id: int
    from_node: int
    to_node: int
    strat_name: str
    resource: str
    enemies: tuple[tuple[str, int], ...]
    expected_yield: float
    cycle_frames: int = 0


@dataclass(frozen=True)
class RoomLogicModel:
    maprando_id: int
    snes_room_id: int
    name: str
    area: str
    subarea: str
    heated: bool
    width_screens: int
    height_screens: int
    nodes: dict[int, NodeModel]
    strats: tuple[StratModel, ...]
    basic_strats: tuple[StratModel, ...]
    item_coords_blocks: dict[int, tuple[int, int]] = field(default_factory=dict)
    leave_runway_tiles: Mapping[int, float] = field(default_factory=dict)
    exit_strats: tuple[StratModel, ...] = ()
    leave_conditions: Mapping[int, frozenset[str]] = field(default_factory=dict)
    leave_runway_max_tiles: Mapping[int, float] = field(default_factory=dict)

    @property
    def active_strats(self) -> tuple[StratModel, ...]:
        """Alias for ``basic_strats`` (populated with the active preset's enabled strats)."""
        return self.basic_strats


@dataclass(frozen=True)
class NodeReach:
    node_id: int
    can_return: bool
    min_heat_frames: int
    min_ammo: dict[str, int]
    strat_names: tuple[str, ...]
    obstacles_cleared: frozenset[str]
    return_to_entry: bool = False
    return_exit_nodes: tuple[int, ...] = ()
    min_energy_damage: int = 0


@dataclass(frozen=True)
class RoomReachability:
    room_id: int
    entry_node_id: int
    reachable_nodes: dict[int, NodeReach]
    blocked_nodes: dict[int, tuple[str, ...]]


@dataclass(frozen=True, slots=True)
class _EvalResult:
    ok: bool
    heat_frames: int = 0
    energy_damage: int = 0
    missiles: int = 0
    supers: int = 0
    power_bombs: int = 0
    missing: tuple[str, ...] = ()
    shine_charge_frames: int = 0

    @property
    def total_ammo(self) -> int:
        return self.missiles + self.supers + self.power_bombs


@dataclass(slots=True)
class _EvalCtx:
    inv: InventorySnapshot
    cleared_obstacles: frozenset[str]
    unlocked_doors: frozenset[int]
    entry_node_id: int
    ignore_obstacles: bool = False
    visiting: frozenset[str] = frozenset()
    memo: dict[str, _EvalResult] = field(default_factory=dict)
    room_id: int = 0
    room_heated: bool = False
    ignore_not: bool = False

    def push(self, symbol: str) -> _EvalCtx:
        return _EvalCtx(
            self.inv, self.cleared_obstacles, self.unlocked_doors,
            self.entry_node_id, self.ignore_obstacles, self.visiting | {symbol}, self.memo,
            self.room_id, self.room_heated, self.ignore_not,
        )


@dataclass(frozen=True, slots=True)
class _WeaponInfo:
    name: str
    damage: int
    categories: frozenset[str]
    use_requires: tuple[Any, ...]
    ammo_type: str | None
    is_aoe: bool


@dataclass(frozen=True, slots=True)
class _EnemyInfo:
    name: str
    hp: int
    invul: frozenset[str]
    damage_multipliers: Mapping[str, float]
    attacks: Mapping[str, int]
    amount_of_drops: int = 1
    drops: Mapping[str, float] = field(default_factory=dict)

    def expected_drop_yield(self, resource: str) -> float:
        """Expected units of ``resource`` dropped per kill."""
        if not self.drops or self.amount_of_drops <= 0:
            return 0.0
        total_w = sum(float(v) for v in self.drops.values())
        if total_w <= 0.0:
            return 0.0
        norm = resource.strip().lower()
        if norm in ("energy", "hp"):
            small = float(self.drops.get("smallEnergy", 0.0)) / total_w
            big = float(self.drops.get("bigEnergy", 0.0)) / total_w
            return self.amount_of_drops * (5.0 * small + 20.0 * big)
        if norm in ("missile", "missiles"):
            return self.amount_of_drops * 2.0 * (float(self.drops.get("missile", 0.0)) / total_w)
        if norm in ("super", "supers", "supermissile"):
            return self.amount_of_drops * (float(self.drops.get("super", 0.0)) / total_w)
        if norm in ("powerbomb", "power_bomb", "pb"):
            return self.amount_of_drops * (float(self.drops.get("powerBomb", 0.0)) / total_w)
        # "any": expected probability of any useful drop
        useful_w = (
            float(self.drops.get("smallEnergy", 0.0))
            + float(self.drops.get("bigEnergy", 0.0))
            + float(self.drops.get("missile", 0.0))
            + float(self.drops.get("super", 0.0))
            + float(self.drops.get("powerBomb", 0.0))
        )
        return self.amount_of_drops * (useful_w / total_w)


def _dedup_missing(items: Iterable[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return tuple(out)


def _missing_rank(missing: tuple[str, ...]) -> tuple[int, int, int]:
    """Rank missing requirement tuples so Basic item/flag blockers beat advanced tech."""
    hard = non_item = 0
    for token in missing:
        if token in {"never", "notable", "advanced", "wall"} or token.startswith("tech:"):
            hard += 1
        elif token not in CANONICAL_ITEMS and not token.startswith("f_"):
            non_item += 1
    return (hard, non_item, len(missing))


def _is_basic_friendly_missing(missing: tuple[str, ...]) -> bool:
    return all(
        token not in {"never", "notable", "advanced"} and not token.startswith("tech:")
        for token in missing
    )


def _door_lock_requirement(lock_type: str) -> list[Any] | None:
    """Convert a normalized door lock string into sm-json-data requirements."""
    norm = lock_type.strip().lower()
    if norm in {"", "blue", "open", "none", "elevator"}:
        return []
    if norm in {"red", "missile", "pink"}:
        return [{"or": [{"ammo": {"type": "Missile", "count": 1}}, {"ammo": {"type": "Super", "count": 1}}]}]
    if norm in {"green", "super"}:
        return [{"ammo": {"type": "Super", "count": 1}}]
    if norm in {"yellow", "orange", "powerbomb", "power_bomb", "pb"}:
        return [{"ammo": {"type": "PowerBomb", "count": 1}}, "Morph"]
    beam_map = {"charge": "Charge", "ice": "Ice", "wave": "Wave", "spazer": "Spazer", "plasma": "Plasma"}
    if norm in beam_map:
        return [beam_map[norm]]
    return None


def strat_requires_come_in_running(
    room: RoomLogicModel | None,
    from_node: int,
    strat_name: str,
) -> tuple[bool, bool]:
    """Return ``(requires_runway, needs_speed)`` when ``strat_name`` from ``from_node`` has no stationary twin."""
    if room is None or not strat_name:
        return False, False
    matching = [
        st for st in getattr(room, "basic_strats", ())
        if st.from_node == from_node and st.name == strat_name
    ]
    if not matching:
        return False, False
    if any(
        st.come_in_running_min_tiles is None
        and st.entrance_condition in (None, "comeInNormally")
        for st in matching
    ):
        return False, False
    cir_matches = [
        st for st in matching
        if st.come_in_running_min_tiles is not None
        or st.entrance_condition not in (None, "comeInNormally")
    ]
    if not cir_matches:
        return False, False
    needs_speed = all(bool(st.come_in_running_needs_speed) for st in cir_matches)
    return True, needs_speed


def _energy_budget_ok(
    inv: InventorySnapshot,
    *,
    heat_frames: int,
    energy_damage: int,
    require_spark_floor: bool = False,
    resource_multiplier: float = BASIC_RESOURCE_MULTIPLIER,
) -> tuple[bool, str | None]:
    """Verify Samus survives combined heat + direct energy loss under active preset rules."""
    has_varia = "Varia" in inv.items
    heat_hp = (
        0
        if (heat_frames <= 0 or has_varia)
        else heat_frames_to_hp(heat_frames, resource_multiplier)
    )
    needed = heat_hp + energy_damage + (_SHINESPARK_MIN_REMAINING_HP if require_spark_floor else 1)
    if inv.effective_energy >= needed:
        return True, None
    return (False, "Varia") if (heat_hp > 0 and not has_varia) else (False, "ETank")


def _match_frg_item_coords(
    item_nodes: list[NodeModel], frg_items: list[dict[str, Any]]
) -> dict[int, tuple[int, int]]:
    """Match full_room_graph.json item block coordinates onto sm-json-data item nodes."""
    if not item_nodes or not frg_items:
        return {}
    if len(item_nodes) == 1 and len(frg_items) == 1:
        it = frg_items[0]
        return {item_nodes[0].node_id: (int(it["blockX"]), int(it["blockY"]))}

    aliases: dict[str, tuple[str, ...]] = {
        "Missile": ("missile",), "Super": ("super",), "PowerBomb": ("power bomb",),
        "ETank": ("energy tank", "e-tank"), "ReserveTank": ("reserve tank",),
        "Morph": ("morph",), "Bombs": ("bomb",), "Charge": ("charge",),
        "Ice": ("ice",), "Wave": ("wave",), "Spazer": ("spazer",), "Plasma": ("plasma",),
        "HiJump": ("hi-jump", "hijump", "hi jump"), "SpaceJump": ("space jump",),
        "SpeedBooster": ("speed booster",), "Grapple": ("grapple",),
        "XRayScope": ("x-ray", "xray"), "Varia": ("varia",), "Gravity": ("gravity",),
        "SpringBall": ("spring ball",), "ScrewAttack": ("screw attack",),
    }

    scored: list[tuple[int, int, int, tuple[int, int]]] = []
    for n_idx, node in enumerate(item_nodes):
        cells = set(node.screen_cells)
        sub = node.node_sub_type.lower()
        als = aliases.get(node.vanilla_item or "", ())
        for f_idx, it in enumerate(frg_items):
            bx, by = int(it["blockX"]), int(it["blockY"])
            fname = str(it.get("name", "")).lower()
            score = (100 if (bx // 16, by // 16) in cells else 0)
            score += 30 if (sub and f"({sub})" in fname) else 0
            score += 20 if any(a in fname for a in als) else 0
            scored.append((score, n_idx, f_idx, (bx, by)))

    scored.sort(key=lambda t: (-t[0], t[1], t[2]))
    used_nodes: set[int] = set()
    used_frg: set[int] = set()
    result: dict[int, tuple[int, int]] = {}
    for _score, n_idx, f_idx, coords in scored:
        if n_idx not in used_nodes and f_idx not in used_frg:
            used_nodes.add(n_idx)
            used_frg.add(f_idx)
            result[item_nodes[n_idx].node_id] = coords
    return result


class RoomLogicIndex:
    """sm-json-data Map Rando logic engine and room-node reachability solver (Basic/Medium/Hard)."""

    _default_singleton: RoomLogicIndex | None = None
    _preset_singletons: dict[str, RoomLogicIndex] = {}
    _supports_fast_reach: bool = True

    def __init__(
        self,
        preset: str = "Basic",
        *,
        sm_json_dir: Path = SM_JSON_DATA_DIR,
        tech_catalog_path: Path = TECH_CATALOG_PATH,
        full_room_graph_path: Path | None = FULL_ROOM_GRAPH_PATH,
        preset_dir: Path | None = None,
    ) -> None:
        self.preset: str = normalize_preset_name(preset)
        self.preset_config: SkillPresetConfig = load_skill_preset(
            self.preset, preset_dir=preset_dir
        )
        self.resource_multiplier: float = self.preset_config.resource_multiplier
        self._sm_json_dir = Path(sm_json_dir)
        self._tech_catalog_path = Path(tech_catalog_path)

        self._numerics: dict[str, int] = self._load_numerics()
        self._helpers: dict[str, list[Any]] = self._load_helpers()
        self._tech_reqs: dict[str, tuple[tuple[str, ...], tuple[Any, ...]]] = {}
        self._implicit_techs: frozenset[str] = self._load_tech_catalog()
        self.preset_techs: frozenset[str] = self.preset_config.enabled_techs
        # Keep `basic_techs` populated with the active preset's enabled techs (+ Implicit)
        # so downstream callers work seamlessly across Basic, Medium, and Hard.
        self.basic_techs: frozenset[str] = self._implicit_techs | self.preset_techs
        self.enabled_notables: frozenset[tuple[int, str]] = self.preset_config.enabled_notables
        self._weapons: dict[str, _WeaponInfo] = self._load_weapons()
        self._weapons_by_category: dict[str, list[_WeaponInfo]] = {}
        for weapon in self._weapons.values():
            for cat in weapon.categories:
                self._weapons_by_category.setdefault(cat, []).append(weapon)
        self._enemies: dict[str, _EnemyInfo] = self._load_enemies()

        frg_items_by_snes: dict[int, list[dict[str, Any]]] = {}
        if full_room_graph_path is not None and Path(full_room_graph_path).is_file():
            frg_data = json.loads(Path(full_room_graph_path).read_text(encoding="utf-8"))
            for entry in frg_data.get("rooms", ()):
                rid = entry.get("roomId")
                if rid is not None and entry.get("items"):
                    frg_items_by_snes[int(rid) & 0xFFFF] = list(entry["items"])

        self._max_basic_inv = InventorySnapshot(
            items=CANONICAL_ITEMS,
            flags=self._load_all_game_flags(),
            energy=1499, max_energy=1499, reserve_energy=400,
            missiles=230, max_missiles=230, supers=50, max_supers=50,
            power_bombs=50, max_power_bombs=50,
        )

        self._rooms_by_snes: dict[int, RoomLogicModel] = {}
        self._rooms_by_mr: dict[int, RoomLogicModel] = {}
        self._load_rooms(frg_items_by_snes)

    @classmethod
    def load_preset(cls, preset: str = "Basic") -> RoomLogicIndex:
        canonical = normalize_preset_name(preset)
        cached = cls._preset_singletons.get(canonical)
        if cached is None:
            cached = cls(preset=canonical)
            cls._preset_singletons[canonical] = cached
            if canonical == "Basic":
                cls._default_singleton = cached
        return cached

    @classmethod
    def load_default(cls, preset: str | None = None) -> RoomLogicIndex:
        resolved = preset if preset is not None else (os.environ.get("MAPRANDO_PRESET") or "Basic")
        return cls.load_preset(resolved)

    @property
    def active_techs(self) -> frozenset[str]:
        return self.basic_techs

    def heat_frames_to_hp(self, heat_frames: int) -> int:
        return heat_frames_to_hp(heat_frames, self.resource_multiplier)

    @property
    def rooms(self) -> dict[int, RoomLogicModel]:
        return self._rooms_by_snes

    def by_snes_room_id(self, room_id: int) -> RoomLogicModel | None:
        return self._rooms_by_snes.get(int(room_id) & 0xFFFF)

    def by_maprando_id(self, mr_id: int) -> RoomLogicModel | None:
        return self._rooms_by_mr.get(int(mr_id))

    def _get_room(self, room_id: int) -> RoomLogicModel | None:
        return self._rooms_by_snes.get(int(room_id) & 0xFFFF) or self._rooms_by_mr.get(int(room_id))

    # ------------------------------------------------------------------
    # Data loading
    # ------------------------------------------------------------------

    def _load_all_game_flags(self) -> frozenset[str]:
        items_path = self._sm_json_dir / "items.json"
        if not items_path.is_file():
            return frozenset()
        return frozenset(json.loads(items_path.read_text(encoding="utf-8")).get("gameFlags", ()))

    def _load_numerics(self) -> dict[str, int]:
        raw: dict[str, Any] = {}
        num_path = self._sm_json_dir / "numerics.json"
        if num_path.is_file():
            for cat in json.loads(num_path.read_text(encoding="utf-8")).get("numericCategories", ()):
                for item in cat.get("numerics", ()):
                    raw[item["name"]] = item["value"]

        # Apply preset numeric overrides matching Rust DifficultyConfig::new.
        pc = self.preset_config
        raw.update(
            {
                "n_gateGlitchLenience": pc.gate_glitch_leniency,
                "n_speedKeepLenience": pc.spike_speed_keep_leniency,
                "n_spikeXModeLenience": pc.spike_xmode_leniency,
                "n_spikeSuitLenience": pc.spike_suit_leniency,
                "n_bombIntoCrystalFlashLenience": pc.bomb_into_cf_leniency,
                "n_jumpIntoCrystalFlashLenience": pc.jump_into_cf_leniency,
                "n_CrystalSparkLenience": pc.crystal_spark_leniency,
                "n_elevatorCrystalFlashLenience": pc.elevator_cf_leniency,
            }
        )

        resolved: dict[str, int] = {}

        def _eval(expr: Any, visiting: set[str]) -> int:
            if isinstance(expr, (int, float)):
                return int(expr)
            if isinstance(expr, str):
                if expr in resolved:
                    return resolved[expr]
                if expr in visiting or expr not in raw:
                    return 0
                visiting.add(expr)
                resolved[expr] = _eval(raw[expr], visiting)
                visiting.remove(expr)
                return resolved[expr]
            if isinstance(expr, dict):
                if "add" in expr:
                    return sum(_eval(x, visiting) for x in expr["add"])
                if "mul" in expr:
                    prod = 1
                    for x in expr["mul"]:
                        prod *= _eval(x, visiting)
                    return prod
            return 0

        for name in raw:
            resolved[name] = _eval(name, set())
        return resolved

    def _resolve_numeric(self, value: Any, default: int = 0) -> int:
        if isinstance(value, (int, float)):
            return int(value)
        if isinstance(value, str):
            return self._numerics.get(value, default)
        if isinstance(value, dict):
            if "add" in value:
                return sum(self._resolve_numeric(x, 0) for x in value["add"])
            if "mul" in value:
                prod = 1
                for x in value["mul"]:
                    prod *= self._resolve_numeric(x, 1)
                return prod
        return default

    def _load_helpers(self) -> dict[str, list[Any]]:
        helpers: dict[str, list[Any]] = {}
        helpers_path = self._sm_json_dir / "helpers.json"
        if helpers_path.is_file():
            for cat in json.loads(helpers_path.read_text(encoding="utf-8")).get("helperCategories", ()):
                for h in cat.get("helpers", ()):
                    helpers[h["name"]] = list(h.get("requires", ()))
        for name, override in _MAPRANDO_HELPER_OVERRIDES.items():
            helpers[name] = list(override)
        return helpers

    def _load_tech_catalog(self) -> frozenset[str]:
        if not self._tech_catalog_path.is_file():
            return _IMPLICIT_TECHS
        data = json.loads(self._tech_catalog_path.read_text(encoding="utf-8"))
        implicit: set[str] = set(_IMPLICIT_TECHS)
        for entry in data.get("techs", ()):
            name = entry["name"]
            self._tech_reqs[name] = (
                tuple(entry.get("techRequires", ())),
                tuple(entry.get("otherRequires", ())),
            )
            if entry.get("maprandoDifficulty", "") == "Implicit":
                implicit.add(name)
        return frozenset(implicit)

    def _load_weapons(self) -> dict[str, _WeaponInfo]:
        weapons: dict[str, _WeaponInfo] = {}
        w_path = self._sm_json_dir / "weapons" / "main.json"
        if not w_path.is_file():
            return weapons
        for entry in json.loads(w_path.read_text(encoding="utf-8")).get("weapons", ()):
            name = entry["name"]
            cats = frozenset(entry.get("categories", ()))
            ammo_type = (
                "Missile" if name == "Missile"
                else "Super" if name == "Super"
                else "PowerBomb" if (name in {"PowerBomb", "PowerBombPeriphery"} or "SpecialBeamAttack" in cats)
                else None
            )
            weapons[name] = _WeaponInfo(
                name=name,
                damage=int(entry.get("damage", 0)),
                categories=cats,
                use_requires=tuple(entry.get("useRequires", ())),
                ammo_type=ammo_type,
                is_aoe=name in {"PowerBomb", "PowerBombPeriphery"},
            )
        return weapons

    def _load_enemies(self) -> dict[str, _EnemyInfo]:
        enemies: dict[str, _EnemyInfo] = {}
        enemies_dir = self._sm_json_dir / "enemies"
        if not enemies_dir.is_dir():
            return enemies
        for path in sorted(enemies_dir.glob("*.json")):
            for entry in json.loads(path.read_text(encoding="utf-8")).get("enemies", ()):
                enemies[entry["name"]] = _EnemyInfo(
                    name=entry["name"],
                    hp=int(entry.get("hp", 1)),
                    invul=frozenset(entry.get("invul", ())),
                    damage_multipliers={str(m["weapon"]): float(m["value"]) for m in entry.get("damageMultipliers", ())},
                    attacks={str(a["name"]): int(a.get("baseDamage", 0)) for a in entry.get("attacks", ())},
                    amount_of_drops=max(0, int(entry.get("amountOfDrops", 1))),
                    drops={str(k): float(v) for k, v in (entry.get("drops") or {}).items()},
                )
        return enemies

    def _load_rooms(self, frg_items_by_snes: dict[int, list[dict[str, Any]]]) -> None:
        raw_rooms: list[tuple[int, int, dict[str, Any]]] = []
        mr_to_snes: dict[int, int] = {}
        for path in sorted((self._sm_json_dir / "region").glob("**/*.json")):
            if path.name == "roomDiagrams.json":
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or "roomAddress" not in data or "nodes" not in data:
                continue
            mr_id = int(data["id"])
            snes_room_id = int(data["roomAddress"], 16) & 0xFFFF
            mr_to_snes[mr_id] = snes_room_id
            raw_rooms.append((mr_id, snes_room_id, data))

        # Resolve enabled notables from preset JSON room IDs when loaded from disk.
        if self.preset_config.enabled_notables_mr:
            resolved_notables: set[tuple[int, str]] = set()
            for n_mr_id, n_name in self.preset_config.enabled_notables_mr:
                n_snes = mr_to_snes.get(n_mr_id)
                if n_snes is not None:
                    resolved_notables.add((n_snes, n_name))
            if resolved_notables:
                self.enabled_notables = frozenset(resolved_notables)

        for mr_id, snes_room_id, data in raw_rooms:
            mask = data.get("mapTileMask") or [[]]
            height_screens, width_screens = len(mask), (len(mask[0]) if mask else 0)
            heated = any(bool(e.get("heated")) for e in (data.get("roomEnvironments") or ()))

            nodes: dict[int, NodeModel] = {}
            item_nodes: list[NodeModel] = []
            for raw_node in data.get("nodes", ()):
                nid = int(raw_node["id"])
                ntype = str(raw_node.get("nodeType", ""))
                cells = tuple(
                    (sx, sy)
                    for sy, row in enumerate(raw_node.get("mapTileMask") or ())
                    for sx, val in enumerate(row)
                    if val == 2
                )
                node_addr = _parse_hex_or_int(raw_node.get("nodeAddress"))
                door_ptr = (node_addr & 0xFFFF) if (node_addr is not None and ntype in _DOOR_NODE_TYPES) else None
                d_envs = raw_node.get("doorEnvironments") or ()
                raw_sub = str(raw_node.get("nodeSubType", ""))
                if (
                    (snes_room_id, nid) in _MAPRANDO_UNLOCKED_DOOR_NODES
                    and raw_sub.strip().lower() in ("closed", "closedwall")
                ):
                    raw_sub = "blue"
                node_model = NodeModel(
                    node_id=nid,
                    name=str(raw_node.get("name", f"Node {nid}")),
                    node_type=ntype,
                    node_sub_type=raw_sub,
                    door_orientation=raw_node.get("doorOrientation"),
                    door_ptr=door_ptr,
                    node_address=node_addr,
                    screen_cells=cells,
                    vanilla_item=raw_node.get("nodeItem"),
                    locks=tuple(raw_node.get("locks") or ()),
                    physics=str(d_envs[0].get("physics", "air")) if d_envs else "air",
                )
                nodes[nid] = node_model
                if ntype == "item":
                    item_nodes.append(node_model)

            all_obstacles = frozenset(str(o["id"]) for o in data.get("obstacles", ()) if "id" in o)
            all_door_ids = frozenset(nid for nid, n in nodes.items() if n.node_type in _DOOR_NODE_TYPES)

            strats: list[StratModel] = []
            basic_strats: list[StratModel] = []
            exit_strats: list[StratModel] = []
            leave_runway_tiles: dict[int, float] = {}
            leave_runway_max_tiles: dict[int, float] = {}
            leave_conditions_mut: dict[int, set[str]] = {}
            empty_inv = InventorySnapshot()
            shine_tiles = float(self.preset_config.shinespark_tiles)

            for idx, raw_s in enumerate(data.get("strats", ())):
                link = raw_s.get("link") or (0, 0)
                from_node, to_node = int(link[0]), int(link[1])
                ec, xc = raw_s.get("entranceCondition"), raw_s.get("exitCondition")
                ec_name, ec_val = _extract_main_condition(ec)
                xc_name, xc_val = _extract_main_condition(xc)
                normal_entry = ec_name is None or ec_name == "comeInNormally"
                normal_exit = xc_name is None or xc_name == "leaveNormally"
                reqs = tuple(raw_s.get("requires") or ())

                from_orient = nodes[from_node].door_orientation if from_node in nodes else None
                to_orient = nodes[to_node].door_orientation if to_node in nodes else None
                ec_techs = _entrance_required_techs(ec_name, ec_val, door_orientation=from_orient)
                xc_techs = _exit_required_techs(xc_name, xc_val, door_orientation=to_orient)
                ec_techs_ok = all(t in self.basic_techs for t in ec_techs)
                xc_techs_ok = all(t in self.basic_techs for t in xc_techs)

                exit_rw_len = 0.0
                if xc_name == "leaveWithRunway" and isinstance(xc_val, Mapping):
                    exit_rw_len = max(0.0, _compute_runway_effective_length(xc_val, length_key="length"))

                # Track unconditional leaveWithRunway lengths per door node (empty_inv) for Basic compat.
                if normal_entry and xc_name == "leaveWithRunway" and exit_rw_len > 0.0:
                    raw_len = float(xc_val.get("length", 0.0) or 0.0)
                    rw_ctx = _EvalCtx(
                        empty_inv, frozenset(), all_door_ids, from_node,
                        ignore_obstacles=False, room_id=snes_room_id, room_heated=heated,
                    )
                    if self._eval_and(reqs, rw_ctx).ok:
                        leave_runway_tiles[from_node] = max(leave_runway_tiles.get(from_node, 0.0), raw_len)

                come_in_running_min: float | None = None
                come_in_running_needs_speed = False
                entrance_meta: dict[str, Any] = {}
                if not normal_entry and ec_name is not None:
                    if ec_name in {"comeInRunning", "comeInJumping"}:
                        sb_mode = ec_val.get("speedBooster")
                        min_t = max(0.5, float(ec_val.get("minTiles", 1.0) or 1.0))
                        max_t = float(ec_val["maxTiles"]) if ec_val.get("maxTiles") is not None else None
                        if max_t is None or self.preset != "Basic":
                            come_in_running_min = min_t
                            come_in_running_needs_speed = sb_mode in ("yes", True)
                        entrance_meta = {
                            "min_tiles": min_t,
                            "max_tiles": max_t,
                            "speed_booster": sb_mode,
                        }
                    elif ec_name in {"comeInShinecharging", "comeInGettingBlueSpeed"}:
                        local_eff = max(
                            0.0,
                            _compute_runway_effective_length(ec_val, length_key="length") - 1.25,
                        )
                        min_t = float(ec_val.get("minTiles", 0.0) or 0.0)
                        come_in_running_min = max(1.0, min_t, shine_tiles - local_eff)
                        come_in_running_needs_speed = True
                        entrance_meta = {
                            "local_eff": local_eff,
                            "min_tiles": min_t,
                            "heated": heated,
                        }
                    elif ec_name in {"comeInShinecharged", "comeInShinechargedJumping"}:
                        come_in_running_needs_speed = True
                    elif ec_name == "comeInWithSpark":
                        come_in_running_needs_speed = True
                        entrance_meta = {
                            "position": str(ec_val.get("position", "any")).strip().lower(),
                            "door_orientation": (from_orient or "").strip().lower(),
                        }
                    elif ec_name == "comeInWithMockball":
                        adj_min = float(ec_val.get("adjacentMinTiles", 255.0) or 255.0)
                        sb_mode = ec_val.get("speedBooster")
                        come_in_running_needs_speed = sb_mode in ("yes", True)
                        entrance_meta = {
                            "adjacent_min_tiles": adj_min,
                            "speed_booster": sb_mode,
                        }
                    elif ec_name in {"comeInSpinning", "comeInBlueSpinning"}:
                        come_in_running_needs_speed = (ec_name == "comeInBlueSpinning") or (
                            ec_val.get("speedBooster") in ("yes", True)
                        )
                        entrance_meta = {
                            "unusable_tiles": float(ec_val.get("unusableTiles", 0.0) or 0.0),
                            "speed_booster": ec_val.get("speedBooster"),
                        }
                    elif ec_name == "comeInSpeedballing":
                        rw_sub = ec_val.get("runway") if isinstance(ec_val.get("runway"), Mapping) else ec_val
                        local_eff = max(
                            0.0,
                            _compute_runway_effective_length(rw_sub, length_key="length") - 1.25,
                        )
                        come_in_running_needs_speed = True
                        entrance_meta = {"local_eff": local_eff, "heated": heated}
                    elif ec_name in {"comeInStutterShinecharging", "comeInStutterGettingBlueSpeed", "comeInStutterWaterShinecharging"}:
                        come_in_running_needs_speed = True
                        entrance_meta = {"min_tiles": float(ec_val.get("minTiles", 1.0) or 1.0)}
                    elif ec_name == "comeInWithDoorStuckSetup":
                        entrance_meta = {"door_orientation": (from_orient or "").strip().lower()}
                    elif ec_name == "comeInWithStoredFallSpeed":
                        entrance_meta = {"fall_speed_in_tiles": int(ec_val.get("fallSpeedInTiles", 1) or 1)}

                # Evaluate preset membership with full inventory + active preset techs/notables.
                is_active_entry = (
                    normal_entry
                    or (ec_techs_ok and (
                        come_in_running_min is not None
                        or ec_name in {
                            "comeInShinecharged", "comeInShinechargedJumping",
                            "comeInWithSpark", "comeInWithBombBoost", "comeInWithMockball",
                            "comeInSpinning", "comeInBlueSpinning", "comeInWithKnockback",
                            "comeInWithIFrames", "comeInWithWallJumpBelow",
                            "comeInWithSpaceJumpBelow", "comeInWithPlatformBelow",
                            "comeInWithGrappleSwing", "comeInSpeedballing",
                            "comeInWithDoorStuckSetup", "comeInWithStoredFallSpeed",
                            "comeInStutterShinecharging", "comeInStutterGettingBlueSpeed",
                            "comeInStutterWaterShinecharging",
                            "comeInSpaceJumping", "comeInBlueSpaceJumping",
                            "comeInWithTemporaryBlue", "comeInWithSpringBallBounce",
                            "comeInWithBlueSpringBallBounce", "comeInWithSidePlatform",
                            "comeInWithDamageBoost", "comeInWithRMode",
                            "comeInWithXMode", "comeInWithGMode",
                            "comeInWithGrappleJump", "comeInWithGrappleTeleport",
                            "comeInWithSamusEaterTeleport", "comeInWithSuperSink",
                        }
                    ))
                )
                # Preserve exact Basic filtering for cross-room entrance types not used in Basic.
                if self.preset == "Basic" and not normal_entry and ec_name not in {
                    "comeInRunning", "comeInShinecharging", "comeInGettingBlueSpeed",
                }:
                    is_active_entry = False

                max_ctx = _EvalCtx(
                    self._max_basic_inv, all_obstacles, all_door_ids,
                    from_node, ignore_obstacles=True, room_id=snes_room_id,
                    room_heated=heated, ignore_not=True,
                )
                is_basic = False
                if is_active_entry and normal_exit:
                    is_basic = self._eval_and(reqs, max_ctx).ok

                is_active_exit = False
                if (
                    not normal_exit
                    and xc_name in _SUPPORTED_CROSS_ROOM_EXITS
                    and is_active_entry
                    and xc_techs_ok
                ):
                    is_active_exit = self._eval_and(reqs, max_ctx).ok

                raw_farm_drops = raw_s.get("farmCycleDrops") or ()
                farm_drops = tuple(
                    (str(fd["enemy"]), max(1, int(fd.get("count", 1))))
                    for fd in raw_farm_drops
                    if isinstance(fd, Mapping) and "enemy" in fd
                )
                cycle_frames = 0
                for req in reqs:
                    if isinstance(req, Mapping) and "cycleFrames" in req:
                        try:
                            cycle_frames = max(cycle_frames, int(req["cycleFrames"]))
                        except (TypeError, ValueError):
                            pass

                strat = StratModel(
                    strat_id=int(raw_s.get("id", idx)),
                    name=str(raw_s.get("name", "")),
                    from_node=from_node,
                    to_node=to_node,
                    requires=reqs,
                    clears_obstacles=tuple(str(x) for x in (raw_s.get("clearsObstacles") or ())),
                    resets_obstacles=tuple(str(x) for x in (raw_s.get("resetsObstacles") or ())),
                    unlocks_doors=tuple(raw_s.get("unlocksDoors") or ()),
                    collects_items=tuple(int(x) for x in (raw_s.get("collectsItems") or ())),
                    sets_flags=tuple(str(x) for x in (raw_s.get("setsFlags") or ())),
                    is_basic=is_basic,
                    farm_cycle_drops=farm_drops,
                    cycle_frames=cycle_frames,
                    come_in_running_min_tiles=come_in_running_min,
                    come_in_running_needs_speed=come_in_running_needs_speed,
                    entrance_condition=ec_name,
                    exit_condition=xc_name,
                    exit_runway_tiles=exit_rw_len,
                    entrance_techs=ec_techs,
                    entrance_meta=entrance_meta,
                )
                strats.append(strat)
                if is_basic:
                    basic_strats.append(strat)
                if is_active_exit and xc_name is not None:
                    exit_strats.append(strat)
                    leave_conditions_mut.setdefault(to_node, set()).add(xc_name)
                    if xc_name == "leaveWithRunway" and exit_rw_len > 0.0:
                        leave_runway_max_tiles[to_node] = max(
                            leave_runway_max_tiles.get(to_node, 0.0), exit_rw_len
                        )

            room = RoomLogicModel(
                maprando_id=mr_id,
                snes_room_id=snes_room_id,
                name=str(data["name"]),
                area=str(data.get("area", "")),
                subarea=str(data.get("subarea", "")),
                heated=heated,
                width_screens=width_screens,
                height_screens=height_screens,
                nodes=nodes,
                strats=tuple(strats),
                basic_strats=tuple(basic_strats),
                item_coords_blocks=_match_frg_item_coords(item_nodes, frg_items_by_snes.get(snes_room_id, [])),
                leave_runway_tiles=leave_runway_tiles,
                exit_strats=tuple(exit_strats),
                leave_conditions={nid: frozenset(conds) for nid, conds in leave_conditions_mut.items()},
                leave_runway_max_tiles=leave_runway_max_tiles,
            )
            self._rooms_by_snes[snes_room_id] = room
            self._rooms_by_mr[mr_id] = room

    # ------------------------------------------------------------------
    # Requirement Evaluator
    # ------------------------------------------------------------------

    @staticmethod
    def _suit_damage_factor(inv: InventorySnapshot) -> float:
        has_v = "Varia" in inv.items
        has_g = "Gravity" in inv.items
        if has_v and has_g:
            return 0.25
        if has_v or has_g:
            return 0.5
        return 1.0

    def _eval_and(self, reqs: Iterable[Any], ctx: _EvalCtx) -> _EvalResult:
        heat_frames = energy_damage = missiles = supers = power_bombs = shine_frames = 0
        missing: list[str] = []
        ok = True
        cur_ctx = ctx

        for req in reqs:
            res = self._eval_req(req, cur_ctx)
            if not res.ok:
                ok = False
                missing.extend(res.missing)
            else:
                heat_frames += res.heat_frames
                energy_damage += res.energy_damage
                missiles += res.missiles
                supers += res.supers
                power_bombs += res.power_bombs
                shine_frames += res.shine_charge_frames
                if res.missiles or res.supers or res.power_bombs:
                    # Debit ammo spent by earlier conjuncts so subsequent enemyKill/or
                    # clauses pick alternative weapons instead of over-spending one pool.
                    cur_ctx = _EvalCtx(
                        cur_ctx.inv.spend(
                            ammo={
                                "Missile": res.missiles,
                                "Super": res.supers,
                                "PowerBomb": res.power_bombs,
                            },
                            resource_multiplier=self.resource_multiplier,
                        ),
                        cur_ctx.cleared_obstacles,
                        cur_ctx.unlocked_doors,
                        cur_ctx.entry_node_id,
                        cur_ctx.ignore_obstacles,
                        cur_ctx.visiting,
                        {},
                        cur_ctx.room_id,
                        cur_ctx.room_heated,
                        cur_ctx.ignore_not,
                    )

        if not ok:
            return _EvalResult(ok=False, missing=_dedup_missing(missing))

        if shine_frames > self.preset_config.max_shinecharge_frames:
            return _EvalResult(ok=False, missing=("tech:canShinechargeMovement",))
        if missiles > ctx.inv.available_ammo("Missile"):
            return _EvalResult(ok=False, missing=("Missile",))
        if supers > ctx.inv.available_ammo("Super"):
            return _EvalResult(ok=False, missing=("Super",))
        if power_bombs > ctx.inv.available_ammo("PowerBomb"):
            return _EvalResult(ok=False, missing=("PowerBomb",))

        e_ok, e_missing = _energy_budget_ok(
            ctx.inv,
            heat_frames=heat_frames,
            energy_damage=energy_damage,
            resource_multiplier=self.resource_multiplier,
        )
        if not e_ok:
            return _EvalResult(ok=False, missing=(e_missing or "ETank",))

        return _EvalResult(
            True, heat_frames, energy_damage, missiles, supers, power_bombs, (), shine_frames
        )

    def _eval_or(self, reqs: Iterable[Any], ctx: _EvalCtx) -> _EvalResult:
        best_ok: _EvalResult | None = None
        best_ok_key: tuple[int, int, int, int, int] = (0, 0, 0, 0, 0)
        best_fail: _EvalResult | None = None
        best_fail_rank: tuple[int, int, int] = (0, 0, 0)
        has_varia = "Varia" in ctx.inv.items

        for req in reqs:
            res = self._eval_req(req, ctx)
            if res.ok:
                eff_heat = 0 if has_varia else self.heat_frames_to_hp(res.heat_frames)
                key = (
                    eff_heat + res.energy_damage,
                    res.power_bombs,
                    res.supers,
                    res.missiles,
                    res.heat_frames,
                )
                if best_ok is None or key < best_ok_key:
                    best_ok, best_ok_key = res, key
            else:
                rank = _missing_rank(res.missing)
                if best_fail is None or rank < best_fail_rank:
                    best_fail, best_fail_rank = res, rank

        if best_ok is not None:
            return best_ok
        return best_fail if best_fail is not None else _EvalResult(ok=False, missing=("never",))

    def _eval_tech(
        self,
        tech_name: str,
        ctx: _EvalCtx,
        *,
        include_other_requires: bool = True,
    ) -> _EvalResult:
        if tech_name not in self.basic_techs:
            return _EvalResult(ok=False, missing=(f"tech:{tech_name}",))
        memo_key = f"T:{tech_name}:{1 if include_other_requires else 0}"
        if memo_key in ctx.memo:
            return ctx.memo[memo_key]
        if tech_name in ctx.visiting:
            return _EvalResult(ok=False, missing=(f"tech:{tech_name}",))
        tech_reqs, other_reqs = self._tech_reqs.get(tech_name, ((), ()))
        if not tech_reqs and (not include_other_requires or not other_reqs):
            res = _EvalResult(ok=True)
        else:
            child_ctx = ctx.push(tech_name)
            reqs_to_eval: list[Any] = []
            for tr in tech_reqs:
                if isinstance(tr, str):
                    reqs_to_eval.append(tr if include_other_requires else {"tech": tr})
                else:
                    reqs_to_eval.append(tr)
            if include_other_requires and other_reqs:
                reqs_to_eval.extend(other_reqs)
            res = self._eval_and(reqs_to_eval, child_ctx)
        ctx.memo[memo_key] = res
        return res

    def _eval_blue_gate_glitch_leniency(self, inv: InventorySnapshot, *, heated: bool) -> _EvalResult:
        """Rust ``apply_blue_gate_glitch_leniency``: combined Missile+Super leniency (+ optional heat)."""
        leniency = max(0, int(self.preset_config.gate_glitch_leniency))
        avail_m = inv.available_ammo("Missile")
        avail_s = inv.available_ammo("Super")
        if avail_m >= leniency:
            use_m, use_s = leniency, 0
        elif avail_m + avail_s >= leniency:
            use_m, use_s = avail_m, leniency - avail_m
        else:
            return _EvalResult(ok=False, missing=("Missile",))
        h_frames = (60 * leniency) if (heated and "Varia" not in inv.items) else 0
        if h_frames > 0:
            if "canHeatRun" not in self.basic_techs:
                return _EvalResult(ok=False, missing=("Varia",))
            ok, miss = _energy_budget_ok(
                inv, heat_frames=h_frames, energy_damage=0, resource_multiplier=self.resource_multiplier
            )
            if not ok:
                return _EvalResult(ok=False, missing=(miss or "Varia",))
        return _EvalResult(ok=True, heat_frames=h_frames, missiles=use_m, supers=use_s)

    def _eval_req(self, req: Any, ctx: _EvalCtx) -> _EvalResult:
        inv = ctx.inv

        if isinstance(req, list):
            return self._eval_and(req, ctx)

        if isinstance(req, str):
            if req in {"free", "PowerBeam"}:
                return _EvalResult(ok=True)
            if req == "never":
                return _EvalResult(ok=False, missing=("never",))
            if req == "h_blueGateGlitchLeniency":
                return self._eval_blue_gate_glitch_leniency(inv, heated=False)
            if req == "h_heatedBlueGateGlitchLeniency":
                return self._eval_blue_gate_glitch_leniency(inv, heated=True)
            if req.startswith("h_"):
                if req in ctx.memo:
                    return ctx.memo[req]
                if req in ctx.visiting or req not in self._helpers:
                    return _EvalResult(ok=False, missing=(req,))
                res = self._eval_and(self._helpers[req], ctx.push(req))
                ctx.memo[req] = res
                return res
            if req.startswith("can"):
                return self._eval_tech(req, ctx)
            if req.startswith("f_"):
                return _EvalResult(ok=True) if req in inv.flags else _EvalResult(ok=False, missing=(req,))
            if (
                req in inv.items
                or (req == "Missile" and inv.max_missiles > 0)
                or (req == "Super" and inv.max_supers > 0)
                or (req == "PowerBomb" and inv.max_power_bombs > 0)
                or (req == "ETank" and inv.max_energy > 99)
                or (req == "ReserveTank" and inv.reserve_energy > 0)
            ):
                return _EvalResult(ok=True)
            return _EvalResult(ok=False, missing=(req,))

        if not isinstance(req, dict) or not req:
            return _EvalResult(ok=True)

        key, val = next(iter(req.items()))

        if key == "and":
            return self._eval_and(val, ctx)
        if key == "or":
            return self._eval_or(val, ctx)
        if key == "not":
            if ctx.ignore_not:
                return _EvalResult(ok=True)
            inner = self._eval_req(val, ctx)
            return _EvalResult(ok=not inner.ok, missing=() if not inner.ok else ("not_condition",))
        if key == "tech":
            return self._eval_tech(str(val), ctx, include_other_requires=False)
        if key == "notable":
            if (ctx.room_id, str(val)) in self.enabled_notables:
                return _EvalResult(ok=True)
            return _EvalResult(ok=False, missing=("notable",))
        if key in _ADVANCED_REQ_KEYS:
            if key == "gainFlashSuit":
                if (
                    "canCarryFlashSuit" in self.basic_techs
                    and int(self.preset_config.flash_suit_distance) > 0
                    and "SpeedBooster" in inv.items
                ):
                    return _EvalResult(ok=True)
                return _EvalResult(
                    ok=False,
                    missing=("SpeedBooster",) if "canCarryFlashSuit" in self.basic_techs else ("tech:canCarryFlashSuit",),
                )
            if key == "useFlashSuit":
                if (
                    "canCarryFlashSuit" in self.basic_techs
                    and int(self.preset_config.flash_suit_distance) > 0
                    and (ctx.ignore_not or "f_HaveFlashSuit" in inv.flags)
                ):
                    return _EvalResult(ok=True)
                return _EvalResult(
                    ok=False,
                    missing=("f_HaveFlashSuit",) if "canCarryFlashSuit" in self.basic_techs else ("tech:canCarryFlashSuit",),
                )
            if key == "gainBlueSuit":
                if (
                    "canCarryBlueSuit" in self.basic_techs
                    and int(self.preset_config.blue_suit_distance) > 0
                    and "SpeedBooster" in inv.items
                ):
                    return _EvalResult(ok=True)
                return _EvalResult(
                    ok=False,
                    missing=("SpeedBooster",) if "canCarryBlueSuit" in self.basic_techs else ("tech:canCarryBlueSuit",),
                )
            if key in {"haveBlueSuit", "blueSuitShinecharge"}:
                if (
                    "canCarryBlueSuit" in self.basic_techs
                    and int(self.preset_config.blue_suit_distance) > 0
                    and (ctx.ignore_not or "f_HaveBlueSuit" in inv.flags)
                ):
                    return _EvalResult(ok=True)
                return _EvalResult(
                    ok=False,
                    missing=("f_HaveBlueSuit",) if "canCarryBlueSuit" in self.basic_techs else ("tech:canCarryBlueSuit",),
                )
            return _EvalResult(ok=False, missing=("advanced",))
        if key in {"noBlueSuit", "noFlashSuit", "refill", "partialRefill", "ammoDrain",
                   "cycleFrames", "simpleCycleFrames", "itemNotCollectedAtNode"}:
            return _EvalResult(ok=True)

        if key == "shineChargeFrames":
            frames = max(0, self._resolve_numeric(val, 0))
            if frames <= self.preset_config.max_shinecharge_frames:
                return _EvalResult(ok=True, shine_charge_frames=frames)
            return _EvalResult(ok=False, missing=("tech:canShinechargeMovement",))

        if key == "ammo":
            ammo_type = str(val["type"])
            count = max(0, self._resolve_numeric(val.get("count", 1), 1))
            if inv.available_ammo(ammo_type) >= count:
                return _EvalResult(
                    ok=True,
                    missiles=count if ammo_type == "Missile" else 0,
                    supers=count if ammo_type == "Super" else 0,
                    power_bombs=count if ammo_type == "PowerBomb" else 0,
                )
            return _EvalResult(ok=False, missing=(ammo_type,))

        if key == "simpleHeatFrames":
            frames = max(0, self._resolve_numeric(val.get("frames", 0) if isinstance(val, dict) else val, 0))
            if frames == 0 or "Varia" in inv.items:
                return _EvalResult(ok=True)
            if "canHeatRun" not in self.basic_techs:
                return _EvalResult(ok=False, missing=("Varia",))
            hp = simple_heat_frames_to_hp(frames)
            if inv.effective_energy >= hp + 1:
                return _EvalResult(ok=True, energy_damage=hp)
            return _EvalResult(ok=False, missing=("Varia",))

        if key in {"heatFrames", "gravitylessHeatFrames", "heatFramesWithEnergyDrops"}:
            frames = max(0, self._resolve_numeric(val.get("frames", 0) if isinstance(val, dict) else val, 0))
            if frames == 0 or "Varia" in inv.items:
                return _EvalResult(ok=True)
            if "canHeatRun" not in self.basic_techs:
                return _EvalResult(ok=False, missing=("Varia",))
            ok, miss = _energy_budget_ok(
                inv, heat_frames=frames, energy_damage=0, resource_multiplier=self.resource_multiplier
            )
            return _EvalResult(ok=True, heat_frames=frames) if ok else _EvalResult(ok=False, missing=(miss or "Varia",))

        if key == "suitlessHeatFrames":
            frames = max(0, self._resolve_numeric(val, 0))
            if frames == 0:
                return _EvalResult(ok=True)
            if "canHeatRun" not in self.basic_techs:
                return _EvalResult(ok=False, missing=("tech:canHeatRun",))
            hp = self.heat_frames_to_hp(frames)
            if inv.effective_energy >= hp + 1:
                return _EvalResult(ok=True, energy_damage=hp)
            return _EvalResult(ok=False, missing=("ETank",))

        if key in {"acidFrames", "gravitylessAcidFrames"}:
            frames = max(0, self._resolve_numeric(val, 0))
            has_v = "Varia" in inv.items
            has_g = ("Gravity" in inv.items) and (key != "gravitylessAcidFrames")
            rate = (0.375 if (has_v and has_g) else (0.75 if (has_v or has_g) else 1.5)) * self.resource_multiplier
            dmg = math.ceil(frames * rate)
            return _EvalResult(ok=True, energy_damage=dmg) if inv.effective_energy > dmg else _EvalResult(ok=False, missing=("Gravity" if not has_g else "ETank",))

        if key in {"lavaFrames", "lavaFramesWithEnergyDrops"}:
            frames = max(0, self._resolve_numeric(val.get("frames", 0) if isinstance(val, dict) else val, 0))
            has_v = "Varia" in inv.items
            has_g = "Gravity" in inv.items
            # Map Rando requires BOTH Gravity and Varia for lava immunity; otherwise requires
            # canSuitlessLavaDive (False in Basic/Medium, True in Hard) scaled by resource_multiplier.
            if frames == 0 or (has_v and has_g):
                return _EvalResult(ok=True)
            if "canSuitlessLavaDive" not in self.basic_techs:
                return _EvalResult(ok=False, missing=("Gravity" if not has_g else "Varia",))
            dmg = math.ceil(frames * self.resource_multiplier * (0.25 if (has_v or has_g) else 0.5))
            return _EvalResult(ok=True, energy_damage=dmg) if inv.effective_energy > dmg else _EvalResult(ok=False, missing=("Gravity" if not has_g else "Varia",))

        if key == "gravitylessLavaFrames":
            frames = max(0, self._resolve_numeric(val, 0))
            dmg = math.ceil(frames * self.resource_multiplier * (0.25 if "Varia" in inv.items else 0.5))
            return _EvalResult(ok=True, energy_damage=dmg) if inv.effective_energy > dmg else _EvalResult(ok=False, missing=("Gravity",))

        if key == "metroidFrames":
            frames = max(0, self._resolve_numeric(val, 0))
            # Map Rando traverse.rs: ceil(frames * resource_multiplier * 0.75 / suit_damage_factor).
            dmg = math.ceil(frames * self.resource_multiplier * 0.75 * self._suit_damage_factor(inv))
            return _EvalResult(ok=True, energy_damage=dmg) if inv.effective_energy > dmg else _EvalResult(ok=False, missing=("ETank",))

        _hazard_base = {
            "spikeHits": 60.0, "thornHits": 16.0, "electricityHits": 30.0,
            "hibashiHits": 30.0, "draygonElectricityFrames": 1.0,
            "samusEaterCycles": 16.0,
        }
        if key in _hazard_base:
            n = max(0, self._resolve_numeric(val, 0))
            dmg = math.ceil(n * _hazard_base[key] * self._suit_damage_factor(inv))
            return _EvalResult(ok=True, energy_damage=dmg) if inv.effective_energy > dmg else _EvalResult(ok=False, missing=("ETank",))

        if key == "shinespark":
            if "SpeedBooster" not in inv.items:
                return _EvalResult(ok=False, missing=("SpeedBooster",))
            if "canShinespark" not in self.basic_techs:
                return _EvalResult(ok=False, missing=("tech:canShinespark",))
            frames = max(0, self._resolve_numeric(val.get("frames", 0), 0)) if isinstance(val, dict) else 0
            excess = max(0, self._resolve_numeric(val.get("excessFrames", 0), 0)) if isinstance(val, dict) else 0
            min_frames = max(0, frames - excess)
            # In Basic/Medium (canManageReserves=False), shinespark drains main energy only.
            # In Hard (canManageReserves=True), Samus can transfer reserves into regular energy first
            # (matching Rust traverse.rs Shinespark evaluation).
            can_manage_reserves = "canManageReserves" in self.basic_techs
            avail_e = int(inv.effective_energy) if can_manage_reserves else int(inv.energy)
            if min_frames > 0 and avail_e < _SHINESPARK_MIN_REMAINING_HP + min_frames:
                return _EvalResult(ok=False, missing=("ETank",))
            actual_drain = min(frames, max(0, avail_e - _SHINESPARK_MIN_REMAINING_HP)) if frames > 0 else 0
            ok, miss = _energy_budget_ok(
                inv,
                heat_frames=0,
                energy_damage=actual_drain,
                require_spark_floor=actual_drain > 0,
                resource_multiplier=self.resource_multiplier,
            )
            return _EvalResult(ok=True, energy_damage=actual_drain) if ok else _EvalResult(ok=False, missing=(miss or "ETank",))

        if key in {"canShineCharge", "getBlueSpeed"}:
            if "SpeedBooster" not in inv.items:
                return _EvalResult(ok=False, missing=("SpeedBooster",))
            if "canDash" not in self.basic_techs:
                return _EvalResult(ok=False, missing=("tech:canDash",))
            eff_tiles = (
                _compute_runway_effective_length(val, length_key="usedTiles")
                if isinstance(val, Mapping)
                else 40.0
            )
            min_tiles = (
                self.preset_config.heated_shinespark_tiles
                if (ctx.room_heated and "Varia" not in inv.items)
                else self.preset_config.shinespark_tiles
            )
            if eff_tiles < min_tiles:
                return _EvalResult(ok=False, missing=("tech:shortCharge",))
            return _EvalResult(ok=True)

        if key == "speedBall":
            if "canSpeedball" not in self.basic_techs:
                return _EvalResult(ok=False, missing=("tech:canSpeedball",))
            if "Morph" not in inv.items:
                return _EvalResult(ok=False, missing=("Morph",))
            if "SpeedBooster" not in inv.items:
                return _EvalResult(ok=False, missing=("SpeedBooster",))
            eff_tiles = (
                _compute_runway_effective_length(
                    val, length_key="length" if "length" in val else "usedTiles"
                )
                if isinstance(val, Mapping)
                else 65.0
            )
            min_tiles = (
                self.preset_config.heated_speed_ball_tiles
                if (ctx.room_heated and "Varia" not in inv.items)
                else self.preset_config.speed_ball_tiles
            )
            if eff_tiles < min_tiles:
                return _EvalResult(ok=False, missing=("tech:canSpeedball",))
            return _EvalResult(ok=True)

        if key == "autoReserveTrigger":
            min_res = (
                max(1, self._resolve_numeric(val.get("minReserveEnergy", 1), 1))
                if isinstance(val, Mapping)
                else 1
            )
            if inv.reserve_energy < min_res:
                return _EvalResult(ok=False, missing=("ReserveTank",))
            return _EvalResult(ok=True)

        if key == "enemyKill":
            return self._eval_enemy_kill(val, ctx)
        if key == "enemyDamage":
            return self._eval_enemy_damage(val, inv)

        if key == "obstaclesCleared":
            if ctx.ignore_obstacles:
                return _EvalResult(ok=True)
            miss_obs = tuple(f"obstacle:{o}" for o in val if str(o) not in ctx.cleared_obstacles)
            return _EvalResult(ok=True) if not miss_obs else _EvalResult(ok=False, missing=miss_obs)

        if key == "obstaclesNotCleared":
            if ctx.ignore_obstacles:
                return _EvalResult(ok=True)
            hit = [str(o) for o in val if str(o) in ctx.cleared_obstacles]
            return _EvalResult(ok=True) if not hit else _EvalResult(ok=False, missing=(f"obstacle_cleared:{hit[0]}",))

        if key == "doorUnlockedAtNode":
            nid = int(val)
            return _EvalResult(ok=True) if (nid in ctx.unlocked_doors or nid == ctx.entry_node_id) else _EvalResult(ok=False, missing=(f"door_unlocked:{nid}",))

        if key == "resetRoom":
            if isinstance(val, dict) and val.get("nodes"):
                ok_r = any(int(n) in ctx.unlocked_doors or int(n) == ctx.entry_node_id for n in val["nodes"])
                return _EvalResult(ok=True) if ok_r else _EvalResult(ok=False, missing=("resetRoom",))
            return _EvalResult(ok=True)

        if key == "disableEquipment":
            eq_name = str(val)
            owns_eq = (eq_name in inv.items) or (eq_name == "ETank" and inv.max_energy > 99)
            if not owns_eq or "canDisableEquipment" in self.basic_techs:
                return _EvalResult(ok=True)
            return _EvalResult(ok=False, missing=("tech:canDisableEquipment",))

        if key in {"resourceCapacity", "resourceAvailable", "resourceMaxCapacity"}:
            return self._eval_resource_min(val, inv, use_max=(key != "resourceAvailable"))
        if key == "resourceAtMost":
            # Models forced regular-energy drain cutscenes (e.g. Big Boy Room 0xDCB1 n2->n1
            # Baby Metroid draining main energy down to 1 HP without triggering Auto-Reserve).
            drain = 0
            for entry in (val if isinstance(val, list) else [val]):
                if isinstance(entry, dict) and str(entry.get("type", "")) == "RegularEnergy":
                    cap = max(0, self._resolve_numeric(entry.get("count", 0), 0))
                    if inv.energy > cap:
                        drain = max(drain, inv.energy - cap)
            return _EvalResult(ok=True, energy_damage=drain)
        if key in {"resourceMissingAtMost", "resourceConsumed"}:
            return _EvalResult(ok=True)
        if key == "itemCollectedAtNode":
            return _EvalResult(ok=False, missing=(f"item_collected:{val}",))
        if key == "ridleyKill":
            return self._eval_ridley_kill(val if isinstance(val, Mapping) else {}, inv)

        return _EvalResult(ok=False, missing=(f"unknown:{key}",))

    @staticmethod
    def _charge_damage(inv: InventorySnapshot) -> float:
        """Exact Rust ``maprando_logic::helpers::get_charge_damage``."""
        if "Charge" not in inv.items:
            return 0.0
        plasma = "Plasma" in inv.items
        spazer = "Spazer" in inv.items
        wave = "Wave" in inv.items
        ice = "Ice" in inv.items
        if plasma:
            base = 300.0 if (wave and ice) else (250.0 if wave else (200.0 if ice else 150.0))
        elif spazer:
            base = 100.0 if (wave and ice) else (70.0 if wave else (60.0 if ice else 40.0))
        elif wave:
            base = 60.0 if ice else 50.0
        elif ice:
            base = 30.0
        else:
            base = 20.0
        return 3.0 * base

    def _eval_ridley_kill(self, val: Mapping[str, Any], inv: InventorySnapshot) -> _EvalResult:
        """Exact Rust ``apply_ridley_requirement`` using active preset ``ridley_proficiency``."""
        prof = float(self.preset_config.ridley_proficiency)
        use_pbs = bool(val.get("powerBombs", True))
        g_mode = bool(val.get("gMode", False))
        stuck = str(val.get("stuck", "") or "").strip().lower()
        boss_hp = 18000.0
        fight_time = 0.0
        charge_dmg = self._charge_damage(inv)
        accuracy = 0.8 + 0.2 * prof
        firing_rate = 0.15 + 0.85 * prof

        if stuck == "bottom":
            super_t, charge_t, missile_t, pb_t = (
                0.34 / firing_rate, 1.1 / firing_rate, 0.17 / firing_rate, 2.65 / firing_rate
            )
        else:
            super_t, charge_t, missile_t, pb_t = (
                0.5 / firing_rate, 1.4 / firing_rate, 0.34 / firing_rate, 3.0 / firing_rate
            )
        charge_dps = (charge_dmg * accuracy / charge_t) if charge_dmg > 0.0 else 0.0
        missile_dps = 100.0 * accuracy / missile_t
        pb_dps = 400.0 * accuracy / pb_t

        avail_s = inv.available_ammo("Super")
        s_used = min(avail_s, math.ceil(boss_hp / (600.0 * accuracy)))
        boss_hp = max(0.0, boss_hp - s_used * 600.0 * accuracy)
        fight_time += s_used * super_t

        if boss_hp > 0.0 and charge_dps >= missile_dps and charge_dmg > 0.0:
            fight_time += math.ceil(boss_hp / (charge_dmg * accuracy)) * charge_t
            boss_hp = 0.0

        m_used = 0
        if boss_hp > 0.0:
            avail_m = inv.available_ammo("Missile")
            m_used = min(avail_m, math.ceil(boss_hp / (100.0 * accuracy)))
            boss_hp = max(0.0, boss_hp - m_used * 100.0 * accuracy)
            fight_time += m_used * missile_t

        if boss_hp > 0.0 and charge_dps >= pb_dps and charge_dmg > 0.0:
            fight_time += math.ceil(boss_hp / (charge_dmg * accuracy)) * charge_t
            boss_hp = 0.0

        pb_used = 0
        if boss_hp > 0.0 and "Morph" in inv.items and use_pbs:
            avail_pb = inv.available_ammo("PowerBomb")
            pb_used = min(avail_pb, math.ceil(boss_hp / (400.0 * accuracy)))
            boss_hp = max(0.0, boss_hp - pb_used * 400.0 * accuracy)
            fight_time += pb_used * pb_t

        if boss_hp > 0.0 and charge_dmg > 0.0:
            fight_time += math.ceil(boss_hp / (charge_dmg * accuracy)) * charge_t
            boss_hp = 0.0

        if boss_hp > 0.0:
            return _EvalResult(ok=False, missing=("Charge",))

        good_time = fight_time * firing_rate * accuracy * (1.0 if stuck else 1.15)
        if (
            (good_time >= 120.0 and "canBePatient" not in self.basic_techs)
            or (good_time >= 180.0 and "canBeVeryPatient" not in self.basic_techs)
            or (good_time >= 360.0 and "canBeExtremelyPatient" not in self.basic_techs)
        ):
            return _EvalResult(ok=False, missing=("Plasma",))

        morph = "Morph" in inv.items
        screw = "ScrewAttack" in inv.items
        base_dps = 0.0 if stuck else 50.0
        if not morph and not screw:
            hit_rate = 1.0 - 0.8 * prof
        elif not morph and screw:
            hit_rate = 1.0 - 1.0 * prof
        else:
            hit_rate = 0.5 - 0.5 * prof
        dmg = base_dps * hit_rate * fight_time
        if dmg > 10000.0:
            return _EvalResult(ok=False, missing=("Varia",))
        e_used = int(dmg * self._suit_damage_factor(inv))
        if "Varia" not in inv.items and not g_mode:
            e_used += int((fight_time + 16.0) * 15.0)
        if inv.effective_energy <= e_used:
            return _EvalResult(ok=False, missing=("Varia" if "Varia" not in inv.items else "ETank",))
        return _EvalResult(ok=True, energy_damage=e_used, missiles=m_used, supers=s_used, power_bombs=pb_used)

    def _eval_boss_enemy_kill(self, boss_name: str, inv: InventorySnapshot) -> _EvalResult:
        """Exact Rust ``boss_requirements.rs`` evaluation for proficiency-scaled bosses."""
        charge_dmg = self._charge_damage(inv)
        suit_factor = self._suit_damage_factor(inv)

        if boss_name == "Phantoon":
            prof = float(self.preset_config.phantoon_proficiency)
            firing_rate = 0.5 + 0.5 * prof
            times: list[float] = []
            if charge_dmg > 0.0:
                times.append(math.ceil(2500.0 / charge_dmg) * 10.0 / firing_rate)
            if inv.max_ammo("Missile") > 0:
                times.append(25.0 * 10.0 / 3.0 / firing_rate)
            if inv.max_ammo("Super") > 0:
                times.append(math.ceil(2500.0 / 600.0) * 30.0)
            if not times:
                return _EvalResult(ok=False, missing=("Charge",))
            kill_time = min(times)
            net_dps = max(0.0, 10.0 * (1.0 - 0.6 * prof) * suit_factor - 4.0 * (0.25 + 0.75 * prof))
            e_used = int(net_dps * kill_time)
            if inv.effective_energy <= e_used:
                return _EvalResult(ok=False, missing=("ETank",))
            return _EvalResult(ok=True, energy_damage=e_used)

        if boss_name in {"Botwoon 1", "Botwoon 2"}:
            prof = float(self.preset_config.botwoon_proficiency)
            second_phase = boss_name == "Botwoon 2"
            boss_hp = 1500.0
            fight_time = 0.0
            c_acc = 0.25 + 0.65 * prof
            s_acc = 0.3 + 0.7 * prof
            m_acc = 0.2 + 0.7 * prof
            f_rate = 0.3 + 0.7 * prof
            m_used = s_used = 0
            if second_phase:
                if charge_dmg > 0.0:
                    fight_time += math.ceil(boss_hp / (charge_dmg * c_acc)) * 3.0 / f_rate
                    boss_hp = 0.0
                else:
                    m_used = min(inv.available_ammo("Missile"), math.ceil(boss_hp / (100.0 * m_acc)))
                    boss_hp = max(0.0, boss_hp - m_used * 100.0 * m_acc)
                    if boss_hp > 0.0:
                        s_used = min(inv.available_ammo("Super"), math.ceil(boss_hp / (300.0 * s_acc)))
                        boss_hp = max(0.0, boss_hp - s_used * 300.0 * s_acc)
            else:
                if charge_dmg >= 450.0:
                    fight_time += math.ceil(boss_hp / (charge_dmg * c_acc)) * 3.0 / f_rate
                    boss_hp = 0.0
                else:
                    s_used = min(inv.available_ammo("Super"), math.ceil(boss_hp / (300.0 * s_acc)))
                    boss_hp = max(0.0, boss_hp - s_used * 300.0 * s_acc)
                    fight_time += s_used * 2.0 / f_rate
                    if boss_hp > 0.0:
                        m_used = min(inv.available_ammo("Missile"), math.ceil(boss_hp / (100.0 * m_acc)))
                        boss_hp = max(0.0, boss_hp - m_used * 100.0 * m_acc)
                        fight_time += m_used * 1.0 / f_rate
                    if boss_hp > 0.0 and charge_dmg > 0.0:
                        fight_time += math.ceil(boss_hp / (charge_dmg * c_acc)) * 3.0 / f_rate
                        boss_hp = 0.0
            if boss_hp > 0.0:
                return _EvalResult(ok=False, missing=("Charge",))
            e_used = 0
            if not second_phase:
                morph = "Morph" in inv.items
                grav = "Gravity" in inv.items
                if not morph and not grav:
                    hm = 1.0 * (1.0 - prof) + 0.25 * prof
                elif not morph and grav:
                    hm = 0.8 * (1.0 - prof) + 0.2 * prof
                elif morph and not grav:
                    hm = 0.7 * (1.0 - prof) + 0.125 * prof
                else:
                    hm = 0.5 * (1.0 - prof)
                hits = round(0.1 * hm * fight_time)
                e_used = int(hits * (96.0 * suit_factor))
                if inv.effective_energy <= e_used:
                    return _EvalResult(ok=False, missing=("ETank",))
            return _EvalResult(ok=True, energy_damage=e_used, missiles=m_used, supers=s_used)

        if boss_name == "Draygon":
            prof = float(self.preset_config.draygon_proficiency)
            boss_hp = 6000.0
            acc = 0.5 + 0.5 * prof
            f_skill = 0.5 + 0.5 * prof
            f_rate = f_skill * (1.0 if "Gravity" in inv.items else 0.5) * (1.0 if "Morph" in inv.items else 0.7)
            goop_c = 1.0 / 15.0
            swoop_c = goop_c * 2.0
            c_rate = (
                (swoop_c + 3.0 * goop_c) * f_rate
                if "Plasma" in inv.items
                else (0.5 * swoop_c + goop_c) * f_rate
            )
            c_dps = c_rate * charge_dmg * acc
            farm_p = 0.1 + 0.2 * prof + 0.7 * prof * prof
            base_farms = 11.0 if ("Plasma" in inv.items and "Wave" in inv.items) else (10.0 if "Plasma" in inv.items else 7.0)
            goop_farms = farm_p * base_farms * (1.0 if "Gravity" in inv.items else 0.6)
            e_farm = 0.0 if int(160 * suit_factor) >= inv.max_energy else (goop_c * goop_farms * (5.0 * 0.02 + 20.0 * 0.12))
            m_farm = goop_c * min(goop_farms * 0.88, float(inv.max_ammo("Missile")))
            s_used = min(float(inv.available_ammo("Super")), boss_hp / 300.0 / acc)
            boss_hp = max(0.0, boss_hp - s_used * acc * 300.0)
            fight_time = s_used / ((5.0 * goop_c + swoop_c) * f_rate)
            if boss_hp > 0.0:
                m_f_rate = (12.0 * goop_c + 3.0 * swoop_c) * f_rate
                net_m = m_f_rate - m_farm
                init_m_dps = 100.0 * m_f_rate * acc
                t_dead = boss_hp / init_m_dps
                t_exh = 0.0 if inv.max_ammo("Missile") == 0 else (inv.available_ammo("Missile") / net_m if net_m > 0.0 else float("inf"))
                t_m = min(t_dead, t_exh)
                fight_time += t_m
                boss_hp = max(0.0, boss_hp - t_m * init_m_dps)
                if t_exh < t_dead:
                    farm_m_dps = 100.0 * m_farm * acc if inv.max_ammo("Missile") > 0 else 0.0
                    overall_dps = max(farm_m_dps, c_dps)
                    if overall_dps <= 0.0:
                        return _EvalResult(ok=False, missing=("Charge",))
                    fight_time += boss_hp / overall_dps
            good_t = fight_time * f_skill * acc
            if (
                (good_t >= 150.0 and "canBePatient" not in self.basic_techs)
                or (good_t >= 240.0 and "canBeVeryPatient" not in self.basic_techs)
                or (good_t >= 360.0 and "canBeExtremelyPatient" not in self.basic_techs)
            ):
                return _EvalResult(ok=False, missing=("Gravity" if "Gravity" not in inv.items else "Charge",))
            grav, morph = "Gravity" in inv.items, "Morph" in inv.items
            if not grav and not morph:
                base_hit = 160.0 * (goop_c + swoop_c) * ((1.0 - 0.9 * prof) ** 0.5)
            elif grav and morph:
                base_hit = 160.0 * 0.5 * (goop_c + swoop_c) * ((1.0 - prof) ** 2)
            else:
                base_hit = 160.0 * (goop_c + swoop_c) * ((1.0 - prof) ** 2)
            net_dps = max(0.0, base_hit * suit_factor - e_farm)
            if net_dps * fight_time > 10000.0:
                return _EvalResult(ok=False, missing=("Gravity" if not grav else "ETank",))
            e_used = int(net_dps * fight_time)
            if inv.effective_energy <= e_used:
                return _EvalResult(ok=False, missing=("ETank",))
            return _EvalResult(ok=True, energy_damage=e_used)

        if boss_name == "Mother Brain 2":
            prof = float(self.preset_config.mother_brain_proficiency)
            boss_hp = 18000.0
            acc = 0.75 + 0.25 * prof
            f_rate = 0.6 + 0.4 * prof
            s_used = min(inv.available_ammo("Super"), math.ceil(boss_hp / (300.0 * acc)))
            boss_hp = max(0.0, boss_hp - s_used * 300.0 * acc)
            fight_time = s_used * 0.35 / f_rate
            if boss_hp > 0.0 and charge_dmg >= 500.0:
                fight_time += math.ceil(boss_hp / (charge_dmg * acc)) * 1.1 / f_rate
                boss_hp = 0.0
            m_used = 0
            if boss_hp > 0.0:
                m_used = min(inv.available_ammo("Missile"), math.ceil(boss_hp / (100.0 * acc)))
                boss_hp = max(0.0, boss_hp - m_used * 100.0 * acc)
                fight_time += m_used * 0.17 / f_rate
            if boss_hp > 0.0 and charge_dmg > 0.0:
                fight_time += math.ceil(boss_hp / (charge_dmg * acc)) * 1.1 / f_rate
                boss_hp = 0.0
            if boss_hp > 0.0:
                return _EvalResult(ok=False, missing=("Charge",))
            if fight_time >= 180.0 and "canBeVeryPatient" not in self.basic_techs:
                return _EvalResult(ok=False, missing=("Charge",))
            dmg = 20.0 * (1.0 - prof) * fight_time
            e_used = int(dmg * suit_factor)
            if "Varia" in inv.items:
                e_used += 300
                if inv.max_energy < 151:
                    return _EvalResult(ok=False, missing=("ETank",))
            else:
                e_used += 600
                if inv.max_energy < 301:
                    return _EvalResult(ok=False, missing=("Varia",))
            if inv.effective_energy <= e_used:
                return _EvalResult(ok=False, missing=("ETank",))
            return _EvalResult(ok=True, energy_damage=e_used, missiles=m_used, supers=s_used)

        return _EvalResult(ok=True)

    def _eval_resource_min(self, entries: Any, inv: InventorySnapshot, *, use_max: bool) -> _EvalResult:
        for entry in (entries if isinstance(entries, list) else [entries]):
            if not isinstance(entry, dict):
                continue
            rtype = str(entry.get("type", ""))
            count = self._resolve_numeric(entry.get("count", 0), 0)
            if rtype == "RegularEnergy" and (inv.max_energy if use_max else inv.energy) < count:
                return _EvalResult(ok=False, missing=("ETank",))
            if rtype == "ReserveEnergy" and inv.reserve_energy < count:
                return _EvalResult(ok=False, missing=("ReserveTank",))
            if rtype == "Energy" and ((inv.max_energy + inv.reserve_energy) if use_max else inv.effective_energy) < count:
                return _EvalResult(ok=False, missing=("ETank",))
            if rtype in _AMMO_TYPES and (inv.max_ammo(rtype) if use_max else inv.available_ammo(rtype)) < count:
                return _EvalResult(ok=False, missing=(rtype,))
        return _EvalResult(ok=True)

    def _eval_enemy_damage(self, val: Mapping[str, Any], inv: InventorySnapshot) -> _EvalResult:
        enemy = self._enemies.get(str(val.get("enemy", "")))
        attack_name = str(val.get("type", "contact"))
        hits = max(1, self._resolve_numeric(val.get("hits", 1), 1))
        base_dmg = enemy.attacks.get(attack_name, next(iter(enemy.attacks.values()), 20)) if enemy else 20
        dmg = math.ceil(base_dmg * self._suit_damage_factor(inv) * hits)
        if inv.effective_energy > dmg:
            return _EvalResult(ok=True, energy_damage=dmg)
        if "Varia" not in inv.items and math.ceil(base_dmg * 0.5 * hits) < inv.effective_energy:
            return _EvalResult(ok=False, missing=("Varia",))
        return _EvalResult(ok=False, missing=("ETank",))

    def _expand_weapon_set(self, names: Iterable[str]) -> set[str]:
        out: set[str] = set()
        for name in names:
            if name in self._weapons:
                out.add(name)
            for w in self._weapons_by_category.get(name, ()):
                out.add(w.name)
        return out

    @staticmethod
    def _weapon_damage_on_enemy(weapon: _WeaponInfo, enemy: _EnemyInfo) -> int:
        if weapon.name in enemy.invul or any(c in enemy.invul for c in weapon.categories):
            return 0
        mult = enemy.damage_multipliers.get(weapon.name, 1.0)
        if weapon.name not in enemy.damage_multipliers:
            for cat in weapon.categories:
                if cat in enemy.damage_multipliers:
                    mult = enemy.damage_multipliers[cat]
                    break
        return int(weapon.damage * mult)

    def _eval_enemy_kill(self, val: Mapping[str, Any], ctx: _EvalCtx) -> _EvalResult:
        groups = val.get("enemies") or ()
        # Route proficiency-scaled bosses through Rust boss_requirements.rs logic.
        flat_names = {str(en) for grp in groups for en in grp}
        for bname in ("Phantoon", "Draygon", "Botwoon 1", "Botwoon 2", "Mother Brain 2"):
            if bname in flat_names:
                return self._eval_boss_enemy_kill(bname, ctx.inv)
        explicit, excluded = val.get("explicitWeapons"), val.get("excludedWeapons")
        allowed = self._expand_weapon_set(explicit) if explicit is not None else set(self._weapons)
        if excluded:
            allowed -= self._expand_weapon_set(excluded)

        usable = [
            w for wname in sorted(allowed)
            if (w := self._weapons.get(wname)) is not None and w.damage > 0 and self._eval_and(w.use_requires, ctx).ok
        ]

        _AMMO_TIER = {"Missile": 0, "Super": 1, "PowerBomb": 2}
        total_m = total_s = total_pb = 0
        for group in groups:
            enemies = [self._enemies.get(str(en), _EnemyInfo(str(en), 100, frozenset(), {}, {})) for en in group]
            if any(
                w.ammo_type is None and all(self._weapon_damage_on_enemy(w, e) > 0 for e in enemies)
                for w in usable
            ):
                continue

            best_type: str | None = None
            best_shots: int | None = None
            best_key: tuple[int, int, int] | None = None
            for w in usable:
                if w.ammo_type is None:
                    continue
                damages = [self._weapon_damage_on_enemy(w, e) for e in enemies]
                if any(d <= 0 for d in damages):
                    continue
                shots = (
                    max(math.ceil(e.hp / d) for e, d in zip(enemies, damages))
                    if w.is_aoe
                    else sum(math.ceil(e.hp / d) for e, d in zip(enemies, damages))
                )
                used = total_m if w.ammo_type == "Missile" else (total_s if w.ammo_type == "Super" else total_pb)
                if used + shots <= ctx.inv.available_ammo(w.ammo_type):
                    tier = _AMMO_TIER.get(w.ammo_type, 2)
                    # Preserve Power Bombs over Supers/Missiles; otherwise prefer fewer shots then cheaper ammo.
                    cand_key = (1 if w.ammo_type == "PowerBomb" else 0, shots, tier)
                    if best_key is None or cand_key < best_key:
                        best_key, best_shots, best_type = cand_key, shots, w.ammo_type

            if best_type is None or best_shots is None:
                return _EvalResult(ok=False, missing=self._best_missing_weapon(explicit, allowed))
            if best_type == "Missile":
                total_m += best_shots
            elif best_type == "Super":
                total_s += best_shots
            else:
                total_pb += best_shots

        return _EvalResult(ok=True, missiles=total_m, supers=total_s, power_bombs=total_pb)

    @staticmethod
    def _best_missing_weapon(explicit: list[str] | None, allowed: set[str]) -> tuple[str, ...]:
        preferred = ("Missile", "Super", "PowerBomb", "Plasma", "ScrewAttack", "Spazer", "Wave", "Ice", "Charge", "Bombs")
        candidates = list(explicit) if explicit else list(allowed)
        for p in preferred:
            if p in candidates or p in allowed:
                return (p,)
        for c in candidates:
            if c in CANONICAL_ITEMS:
                return (c,)
        return ("Missile",)

    # ------------------------------------------------------------------
    # Node Locks & Room-Node Reachability
    # ------------------------------------------------------------------

    def _eval_node_locks(
        self,
        node: NodeModel,
        ctx: _EvalCtx,
        *,
        door_locks: Mapping[int, str] | None,
        is_entry: bool = False,
        room_id: int | None = None,
    ) -> _EvalResult:
        """Evaluate external door_locks and internal sm-json-data node locks."""
        tot_h = tot_d = tot_m = tot_s = tot_pb = 0

        if not is_entry and door_locks is not None and node.node_id in door_locks:
            norm = door_locks[node.node_id].strip().lower()
            if norm in {"wall", "closedwall", "closed"}:
                return _EvalResult(ok=False, missing=("wall",))
            if norm in {"gray", "grey"}:
                if node.node_id not in ctx.unlocked_doors and not node.locks:
                    return _EvalResult(ok=False, missing=("gray_lock",))
            else:
                lock_req = _door_lock_requirement(norm)
                if lock_req is None:
                    return _EvalResult(ok=False, missing=(norm,))
                if lock_req:
                    res = self._eval_and(lock_req, ctx)
                    if not res.ok:
                        return res
                    tot_h += res.heat_frames
                    tot_d += res.energy_damage
                    tot_m += res.missiles
                    tot_s += res.supers
                    tot_pb += res.power_bombs

        if room_id is not None and (room_id, node.node_id) in _MAPRANDO_UNLOCKED_DOOR_NODES:
            return _EvalResult(True, tot_h, tot_d, tot_m, tot_s, tot_pb)

        for lk in node.locks:
            if str(lk.get("lockType", "")) in {"coloredDoor", "permanent", "escapeFunnel"}:
                continue
            lock_cond = lk.get("lock")
            if lock_cond and not self._eval_and(lock_cond, ctx).ok:
                continue
            unlock_strats = lk.get("unlockStrats") or ()
            if not unlock_strats:
                continue
            u_res = self._eval_or([{"and": list(u.get("requires") or ())} for u in unlock_strats], ctx)
            if not u_res.ok:
                return u_res
            tot_h += u_res.heat_frames
            tot_d += u_res.energy_damage
            tot_m += u_res.missiles
            tot_s += u_res.supers
            tot_pb += u_res.power_bombs

        return _EvalResult(True, tot_h, tot_d, tot_m, tot_s, tot_pb)

    def exit_capabilities_for_door(
        self,
        room_id: int,
        door_node_id: int,
        inv: InventorySnapshot,
        *,
        incoming_runway: Mapping[tuple[int, int], float] | None = None,
        incoming_caps: Mapping[tuple[int, int], frozenset[str]] | None = None,
    ) -> tuple[float, frozenset[str]]:
        """Return ``(max_runway_tiles, exit_conditions)`` deliverable out of ``door_node_id``."""
        room = self._get_room(room_id)
        if room is None:
            return 0.0, frozenset()
        best_rw = float(room.leave_runway_tiles.get(door_node_id, 0.0))
        caps: set[str] = set()
        if best_rw > 0.0:
            caps.add("leaveWithRunway")
        if room.exit_strats:
            all_doors = frozenset(nid for nid, n in room.nodes.items() if n.node_type in _DOOR_NODE_TYPES)
            ctx = _EvalCtx(
                inv, frozenset(), all_doors, door_node_id,
                ignore_obstacles=True, room_id=room.snes_room_id, room_heated=room.heated,
            )
            for st in room.exit_strats:
                if st.to_node != door_node_id or st.exit_condition is None:
                    continue
                ec = st.entrance_condition
                if ec is not None and ec != "comeInNormally":
                    if incoming_runway is None and incoming_caps is None:
                        continue
                    in_rw = float((incoming_runway or {}).get((room.snes_room_id, st.from_node), 0.0))
                    in_caps = (incoming_caps or {}).get((room.snes_room_id, st.from_node), frozenset())
                    if not self._strat_entrance_ok(
                        st,
                        room,
                        inv,
                        entry_node_id=st.from_node,
                        entry_runway_tiles=in_rw,
                        entry_capabilities=in_caps,
                    ):
                        continue
                if self._eval_and(st.requires, ctx).ok:
                    caps.add(st.exit_condition)
                    if st.exit_condition == "leaveWithRunway" and st.exit_runway_tiles > best_rw:
                        best_rw = st.exit_runway_tiles
        if "SpeedBooster" in inv.items and "canDash" in self.basic_techs:
            shine_t = (
                self.preset_config.heated_shinespark_tiles
                if (room.heated and "Varia" not in inv.items)
                else self.preset_config.shinespark_tiles
            )
            if best_rw >= shine_t:
                caps.add("leaveShinecharged")
        return best_rw, frozenset(caps)

    def _strat_entrance_ok(
        self,
        strat: StratModel,
        room: RoomLogicModel,
        inv: InventorySnapshot,
        *,
        entry_node_id: int,
        entry_runway_tiles: float,
        entry_capabilities: frozenset[str],
    ) -> bool:
        """Check whether ``strat``'s cross-room entrance condition is satisfied."""
        ec = strat.entrance_condition
        if ec is None or ec == "comeInNormally":
            return True
        if strat.from_node != entry_node_id:
            return False
        if strat.entrance_techs and not all(t in self.basic_techs for t in strat.entrance_techs):
            return False
        meta = strat.entrance_meta
        shine_tiles = (
            self.preset_config.heated_shinespark_tiles
            if (room.heated and "Varia" not in inv.items)
            else self.preset_config.shinespark_tiles
        )
        if ec in {"comeInRunning", "comeInJumping"}:
            min_t = float(meta.get("min_tiles", strat.come_in_running_min_tiles or 1.0))
            max_t = meta.get("max_tiles")
            if entry_runway_tiles < min_t:
                return False
            if max_t is not None and entry_runway_tiles > float(max_t) and self.preset == "Basic":
                return False
            sb_mode = meta.get("speed_booster")
            if sb_mode in ("yes", True) and "SpeedBooster" not in inv.items:
                return False
            if sb_mode in ("no", False) and "SpeedBooster" in inv.items and "canDisableEquipment" not in self.basic_techs:
                return False
            return True
        if ec in {"comeInShinecharging", "comeInGettingBlueSpeed"}:
            if "SpeedBooster" not in inv.items or "canDash" not in self.basic_techs:
                return False
            local_eff = float(meta.get("local_eff", 0.0))
            min_t = float(meta.get("min_tiles", 0.0))
            return entry_runway_tiles >= min_t and (entry_runway_tiles + local_eff) >= shine_tiles
        if ec in {"comeInShinecharged", "comeInShinechargedJumping"}:
            if "SpeedBooster" not in inv.items:
                return False
            return ("leaveShinecharged" in entry_capabilities) or (entry_runway_tiles >= shine_tiles)
        if ec == "comeInWithSpark":
            if "SpeedBooster" not in inv.items:
                return False
            return (
                "leaveWithSpark" in entry_capabilities
                or "leaveShinecharged" in entry_capabilities
                or entry_runway_tiles >= shine_tiles
            )
        if ec == "comeInWithBombBoost":
            if "Morph" not in inv.items:
                return False
            if "Bombs" not in inv.items and inv.available_ammo("PowerBomb") < 1:
                return False
            return ("leaveWithRunway" in entry_capabilities) or (entry_runway_tiles >= 1.0)
        if ec == "comeInWithMockball":
            if "Morph" not in inv.items:
                return False
            sb_mode = meta.get("speed_booster")
            if sb_mode in ("yes", True) and "SpeedBooster" not in inv.items:
                return False
            adj_min = float(meta.get("adjacent_min_tiles", 255.0))
            return ("leaveWithMockball" in entry_capabilities) or (entry_runway_tiles >= adj_min)
        if ec == "comeInSpinning":
            sb_mode = meta.get("speed_booster")
            if sb_mode in ("yes", True) and "SpeedBooster" not in inv.items:
                return False
            unusable = float(meta.get("unusable_tiles", 0.0))
            return ("leaveSpinning" in entry_capabilities) or (entry_runway_tiles > unusable)
        if ec == "comeInBlueSpinning":
            if "SpeedBooster" not in inv.items:
                return False
            unusable = float(meta.get("unusable_tiles", 0.0))
            return ("leaveSpinning" in entry_capabilities) or ((entry_runway_tiles - unusable) >= shine_tiles)
        if ec == "comeInSpeedballing":
            if "Morph" not in inv.items or "SpeedBooster" not in inv.items:
                return False
            local_eff = float(meta.get("local_eff", 0.0))
            sb_tiles = (
                self.preset_config.heated_speed_ball_tiles
                if (room.heated and "Varia" not in inv.items)
                else self.preset_config.speed_ball_tiles
            )
            return ("leaveWithMockball" in entry_capabilities) or ((entry_runway_tiles + local_eff) >= sb_tiles)
        if ec in {"comeInStutterShinecharging", "comeInStutterGettingBlueSpeed", "comeInStutterWaterShinecharging"}:
            if "SpeedBooster" not in inv.items:
                return False
            min_t = float(meta.get("min_tiles", 1.0))
            return entry_runway_tiles >= min_t
        if ec == "comeInWithWallJumpBelow":
            return bool(entry_capabilities & {"leaveWithDoorFrameBelow", "leaveWithPlatformBelow"})
        if ec == "comeInWithSpaceJumpBelow":
            return ("SpaceJump" in inv.items) and bool(
                entry_capabilities & {"leaveWithDoorFrameBelow", "leaveWithPlatformBelow"}
            )
        if ec == "comeInWithPlatformBelow":
            return bool(entry_capabilities & {"leaveWithPlatformBelow", "leaveWithDoorFrameBelow"})
        if ec == "comeInWithGrappleSwing":
            return ("Grapple" in inv.items) and ("leaveWithGrappleSwing" in entry_capabilities)
        if ec == "comeInWithIFrames":
            return bool(entry_capabilities & {"leaveWithIFrames", "leaveWithDamage"})
        if ec == "comeInWithKnockback":
            return bool(entry_capabilities & {"leaveWithKnockback", "leaveWithDamage"})
        if ec == "comeInWithDoorStuckSetup":
            return ("leaveWithRunway" in entry_capabilities) or (entry_runway_tiles >= 1.0)
        if ec == "comeInWithStoredFallSpeed":
            return "leaveWithStoredFallSpeed" in entry_capabilities
        if ec in {"comeInSpaceJumping", "comeInBlueSpaceJumping"}:
            if "SpaceJump" not in inv.items:
                return False
            if ec == "comeInBlueSpaceJumping" and "SpeedBooster" not in inv.items:
                return False
            return ("leaveSpaceJumping" in entry_capabilities) or ("leaveSpinning" in entry_capabilities) or (entry_runway_tiles >= 1.0)
        if ec == "comeInWithTemporaryBlue":
            return ("SpeedBooster" in inv.items) and (
                "leaveWithTemporaryBlue" in entry_capabilities
                or "leaveWithRunway" in entry_capabilities
                or entry_runway_tiles >= 1.0
            )
        if ec in {"comeInWithSpringBallBounce", "comeInWithBlueSpringBallBounce"}:
            if "Morph" not in inv.items or "SpringBall" not in inv.items:
                return False
            if ec == "comeInWithBlueSpringBallBounce" and "SpeedBooster" not in inv.items:
                return False
            return ("leaveWithSpringBallBounce" in entry_capabilities) or (entry_runway_tiles >= 1.0)
        if ec == "comeInWithSidePlatform":
            return bool(entry_capabilities & {"leaveWithSidePlatform", "leaveWithPlatformBelow", "leaveWithRunway"}) or (entry_runway_tiles >= 1.0)
        if ec == "comeInWithDamageBoost":
            return bool(entry_capabilities & {"leaveWithDamage", "leaveWithKnockback", "leaveWithIFrames"})
        if ec == "comeInWithRMode":
            return inv.reserve_energy > 0
        if ec == "comeInWithXMode":
            return inv.reserve_energy > 0 or ("canXMode" in self.basic_techs)
        if ec == "comeInWithGMode":
            return bool(entry_capabilities & {"leaveWithGMode", "leaveWithGModeSetup"}) or inv.reserve_energy > 0
        if ec == "comeInWithGrappleJump":
            return ("Grapple" in inv.items) and ("leaveWithGrappleJump" in entry_capabilities or "leaveWithGrappleSwing" in entry_capabilities)
        if ec == "comeInWithGrappleTeleport":
            return ("Grapple" in inv.items) and ("leaveWithGrappleTeleport" in entry_capabilities)
        if ec == "comeInWithSamusEaterTeleport":
            return "leaveWithSamusEaterTeleport" in entry_capabilities
        if ec == "comeInWithSuperSink":
            return "leaveWithSuperSink" in entry_capabilities
        return False

    def _run_room_dijkstra(
        self,
        room: RoomLogicModel,
        start_node_id: int,
        inv: InventorySnapshot,
        *,
        cleared_obstacles: frozenset[str],
        initial_unlocked: frozenset[int],
        entry_node_id: int,
        entry_runway_tiles: float = 0.0,
        entry_capabilities: frozenset[str] = frozenset(),
    ) -> dict[tuple[int, frozenset[str]], tuple[int, int, int, int, int, tuple[str, ...]]]:
        """Dijkstra over (node_id, obstacles_cleared) using room.basic_strats (active preset strats)."""
        strats_by_from: dict[int, list[StratModel]] = {}
        for s in room.basic_strats:
            if not self._strat_entrance_ok(
                s,
                room,
                inv,
                entry_node_id=entry_node_id,
                entry_runway_tiles=entry_runway_tiles,
                entry_capabilities=entry_capabilities,
            ):
                continue
            strats_by_from.setdefault(s.from_node, []).append(s)

        start_state: tuple[int, frozenset[str], frozenset[str]] = (
            start_node_id,
            cleared_obstacles,
            frozenset(),
        )
        best_full: dict[
            tuple[int, frozenset[str], frozenset[str]],
            tuple[int, int, int, int, int, tuple[str, ...]],
        ] = {start_state: (0, 0, 0, 0, 0, ())}
        best_cir_pen: dict[tuple[int, frozenset[str], frozenset[str]], int] = {start_state: 0}
        inv_by_extra_flags: dict[frozenset[str], InventorySnapshot] = {frozenset(): inv}
        # Room-local action flags set via intra-room strats (e.g. Use Acid Statue in 0xB1E5).
        # Boss flags and f_MaridiaTubeBroken stay managed by the world/goal planner.
        _local_action_flags = frozenset(
            {
                "f_UsedAcidChozoStatue",
                "f_ShaktoolDoneDigging",
                "f_UsedBowlingStatue",
                "f_ClearedSpeedBoosterLavaTrap",
                "f_KilledMetroidRoom1",
                "f_KilledMetroidRoom2",
                "f_KilledMetroidRoom3",
                "f_KilledMetroidRoom4",
            }
        )
        # Weight scarce Power Bombs above moderate contact damage so Bomb-less rooms
        # like Morph Ball Room prefer 1-PB Run Through over 3-PB Sidehopper Kill, and
        # prefer stationary strats over fragile cross-room entrance strats when equal.
        def _rank(
            e_d: int, h_f: int, m_c: int, s_c: int, pb_c: int, hops_n: int, cir_pen: int = 0
        ) -> tuple[int, int, int, int, int]:
            w_cost = e_d + 45 * pb_c + 8 * s_c + 2 * m_c + cir_pen
            return (w_cost, e_d, m_c + s_c + pb_c, h_f, hops_n)

        pq: list[tuple[int, int, int, int, int, int, frozenset[str], frozenset[str]]] = [
            (0, 0, 0, 0, 0, start_node_id, cleared_obstacles, frozenset())
        ]

        while pq:
            w_c, e_tot, ammo_tot, heat_f, hops, u, obs, extra_flags = heapq.heappop(pq)
            cur_state = (u, obs, extra_flags)
            cur = best_full.get(cur_state)
            if cur is None:
                continue
            cur_e, cur_h, cur_m, cur_s, cur_pb, cur_names = cur
            cur_cir_pen = best_cir_pen.get(cur_state, 0)
            if (w_c, e_tot, ammo_tot, heat_f, hops) > _rank(
                cur_e, cur_h, cur_m, cur_s, cur_pb, len(cur_names), cur_cir_pen
            ):
                continue

            state_inv = inv_by_extra_flags.get(extra_flags)
            if state_inv is None:
                state_inv = InventorySnapshot(
                    items=inv.items,
                    flags=inv.flags | extra_flags,
                    energy=inv.energy,
                    max_energy=inv.max_energy,
                    reserve_energy=inv.reserve_energy,
                    missiles=inv.missiles,
                    max_missiles=inv.max_missiles,
                    supers=inv.supers,
                    max_supers=inv.max_supers,
                    power_bombs=inv.power_bombs,
                    max_power_bombs=inv.max_power_bombs,
                )
                inv_by_extra_flags[extra_flags] = state_inv

            ctx = _EvalCtx(
                state_inv, obs, initial_unlocked, entry_node_id,
                room_id=room.snes_room_id, room_heated=room.heated,
            )
            for strat in strats_by_from.get(u, ()):
                next_obs = (obs | frozenset(strat.clears_obstacles)) - frozenset(strat.resets_obstacles)
                gained_flags = (
                    frozenset(f for f in strat.sets_flags if f in _local_action_flags)
                    if strat.sets_flags
                    else frozenset()
                )
                next_flags = extra_flags | gained_flags if gained_flags else extra_flags
                if strat.to_node == u and next_obs == obs and next_flags == extra_flags:
                    continue
                ev = self._eval_and(strat.requires, ctx)
                if not ev.ok:
                    continue

                new_h, new_e = cur_h + ev.heat_frames, cur_e + ev.energy_damage
                new_m, new_s, new_pb = cur_m + ev.missiles, cur_s + ev.supers, cur_pb + ev.power_bombs
                if (
                    new_m > inv.available_ammo("Missile")
                    or new_s > inv.available_ammo("Super")
                    or new_pb > inv.available_ammo("PowerBomb")
                ):
                    continue
                if not _energy_budget_ok(
                    inv,
                    heat_frames=new_h,
                    energy_damage=new_e,
                    resource_multiplier=self.resource_multiplier,
                )[0]:
                    continue

                is_stationary = (
                    strat.come_in_running_min_tiles is None
                    and strat.entrance_condition in (None, "comeInNormally")
                )
                step_cir_pen = (
                    0
                    if is_stationary
                    else (6 if strat.come_in_running_needs_speed else 2)
                )
                new_cir_pen = cur_cir_pen + step_cir_pen
                new_names = cur_names + (strat.name,)
                new_key = _rank(new_e, new_h, new_m, new_s, new_pb, len(new_names), new_cir_pen)
                nxt_state = (strat.to_node, next_obs, next_flags)
                prev = best_full.get(nxt_state)
                if prev is None or new_key < _rank(
                    prev[0], prev[1], prev[2], prev[3], prev[4], len(prev[5]), best_cir_pen.get(nxt_state, 0)
                ):
                    best_full[nxt_state] = (new_e, new_h, new_m, new_s, new_pb, new_names)
                    best_cir_pen[nxt_state] = new_cir_pen
                    heapq.heappush(pq, (*new_key, strat.to_node, next_obs, next_flags))

        best: dict[tuple[int, frozenset[str]], tuple[int, int, int, int, int, tuple[str, ...]]] = {}
        best_collapsed_key: dict[tuple[int, frozenset[str]], tuple[int, int, int, int, int]] = {}
        for st_key, val in best_full.items():
            u_id, obs_set, _ef = st_key
            rk = _rank(val[0], val[1], val[2], val[3], val[4], len(val[5]), best_cir_pen.get(st_key, 0))
            out_key = (u_id, obs_set)
            if out_key not in best_collapsed_key or rk < best_collapsed_key[out_key]:
                best_collapsed_key[out_key] = rk
                best[out_key] = val
        return best

    def _cheapest_missing_path(
        self,
        room: RoomLogicModel,
        start_node_id: int,
        target_node_ids: frozenset[int],
        inv: InventorySnapshot,
        *,
        cleared_obstacles: frozenset[str],
        unlocked_doors: frozenset[int],
        entry_node_id: int,
        door_locks: Mapping[int, str] | None = None,
        check_target_lock: bool = False,
    ) -> tuple[str, ...] | None:
        """Find minimum-blocker active-preset path from start_node_id to any target in target_node_ids."""
        if not target_node_ids:
            return None
        strats_by_from: dict[int, list[StratModel]] = {}
        for s in room.basic_strats:
            if s.come_in_running_min_tiles is not None or s.entrance_condition not in (None, "comeInNormally"):
                continue
            if s.from_node != s.to_node:
                strats_by_from.setdefault(s.from_node, []).append(s)

        ctx = _EvalCtx(
            inv, cleared_obstacles, unlocked_doors, entry_node_id,
            ignore_obstacles=True, room_id=room.snes_room_id, room_heated=room.heated,
        )
        best_cost: dict[int, tuple[int, int, int, int]] = {start_node_id: (0, 0, 0, 0)}
        best_missing: dict[int, tuple[str, ...]] = {start_node_id: ()}
        pq: list[tuple[int, int, int, int, int]] = [(0, 0, 0, 0, start_node_id)]
        best_goal: tuple[tuple[int, int, int, int], tuple[str, ...]] | None = None
        inf = (9999, 9999, 9999, 9999)

        while pq:
            c0, c1, c2, hops, u = heapq.heappop(pq)
            if (c0, c1, c2, hops) > best_cost.get(u, inf):
                continue

            if u in target_node_ids and u != start_node_id:
                cand = best_missing[u]
                if check_target_lock:
                    lk = self._eval_node_locks(room.nodes[u], ctx, door_locks=door_locks, is_entry=(u == entry_node_id), room_id=room.snes_room_id)
                    if not lk.ok:
                        cand = _dedup_missing(cand + lk.missing)
                goal_cost = (*_missing_rank(cand), hops)
                if best_goal is None or goal_cost < best_goal[0]:
                    best_goal = (goal_cost, cand)
                continue

            for strat in strats_by_from.get(u, ()):
                ev = self._eval_and(strat.requires, ctx)
                comb = _dedup_missing(best_missing[u] + (() if ev.ok else ev.missing))
                nxt_cost = (*_missing_rank(comb), hops + 1)
                if nxt_cost < best_cost.get(strat.to_node, inf):
                    best_cost[strat.to_node] = nxt_cost
                    best_missing[strat.to_node] = comb
                    heapq.heappush(pq, (*nxt_cost, strat.to_node))

        return best_goal[1] if best_goal is not None else None

    def reachable_in_room(
        self,
        room_id: int,
        entry_node_id: int,
        inv: InventorySnapshot,
        *,
        door_locks: Mapping[int, str] | None = None,
        cleared_obstacles: frozenset[str] = frozenset(),
        return_analysis: str = "all",
        compute_blocked: bool = True,
        entry_runway_tiles: float = 0.0,
        entry_capabilities: frozenset[str] = frozenset(),
    ) -> RoomReachability:
        """Compute active-preset Map Rando reachability, returnability, and blockers inside one room.

        ``return_analysis`` controls per-node return Dijkstra cost:
          - ``"all"`` (default): analyze returnability for every reached node.
          - ``"items"``: analyze returnability only for item nodes (used by global planners
            that compute cross-room returnability via their own reverse Dijkstra).
          - ``"none"``: skip per-node returnability checks (used by door-only return probes).
        """
        room = self._get_room(room_id)
        if room is None:
            return RoomReachability(int(room_id), int(entry_node_id), {}, {})

        if entry_node_id not in room.nodes:
            return RoomReachability(
                room.snes_room_id,
                int(entry_node_id),
                {},
                {nid: ("invalid_entry_node",) for nid, n in room.nodes.items() if n.node_type in _DOOR_NODE_TYPES or n.node_type == "item"},
            )

        init_ctx = _EvalCtx(
            inv, cleared_obstacles, frozenset({entry_node_id}), entry_node_id,
            room_id=room.snes_room_id, room_heated=room.heated,
        )
        initial_unlocked = frozenset(
            {entry_node_id}
            | {
                nid for nid, n in room.nodes.items()
                if n.node_type in _DOOR_NODE_TYPES and nid != entry_node_id
                and self._eval_node_locks(n, init_ctx, door_locks=door_locks, room_id=room.snes_room_id).ok
            }
        )

        fwd = self._run_room_dijkstra(
            room, entry_node_id, inv,
            cleared_obstacles=cleared_obstacles,
            initial_unlocked=initial_unlocked,
            entry_node_id=entry_node_id,
            entry_runway_tiles=entry_runway_tiles,
            entry_capabilities=entry_capabilities,
        )
        # Once Mother Brain is defeated, all Zebetites and Mother Brain are gone and
        # the Left Blast Door (n1) escape exit is directly reachable from inside the MB chamber
        # (or from Right Door n2 when Samus has Morph to cross the two 1-tile corridor tunnels).
        if (
            room.snes_room_id == 0xDD58
            and "f_DefeatedMotherBrain" in inv.flags
            and 1 in room.nodes
            and (entry_node_id != 2 or "Morph" in inv.items)
        ):
            fwd.setdefault((1, cleared_obstacles), (0, 0, 0, 0, 0, ("MotherBrainEscape",)))

        states_by_node: dict[int, list[tuple[frozenset[str], tuple[int, int, int, int, int, tuple[str, ...]]]]] = {}
        for (nid, obs), val in fwd.items():
            states_by_node.setdefault(nid, []).append((obs, val))
        for states in states_by_node.values():
            states.sort(key=lambda x: (x[1][0], x[1][2] + x[1][3] + x[1][4], x[1][1], len(x[1][5])))

        door_unlock_costs: dict[int, _EvalResult] = {}
        door_lock_failures: dict[int, tuple[str, ...]] = {}
        item_lock_failures: dict[int, tuple[str, ...]] = {}

        for nid, node in room.nodes.items():
            if nid not in states_by_node:
                continue
            if node.node_type in _DOOR_NODE_TYPES:
                if nid == entry_node_id:
                    door_unlock_costs[nid] = _EvalResult(ok=True)
                    continue
                best_lk: _EvalResult | None = None
                last_fail: tuple[str, ...] = ()
                for obs, (e_dmg, h_f, m_c, s_c, pb_c, _) in states_by_node[nid]:
                    rem_inv = inv.spend(
                        heat_frames=h_f,
                        energy_damage=e_dmg,
                        ammo={"Missile": m_c, "Super": s_c, "PowerBomb": pb_c},
                        resource_multiplier=self.resource_multiplier,
                    )
                    lk = self._eval_node_locks(
                        node,
                        _EvalCtx(
                            rem_inv, obs, initial_unlocked, entry_node_id,
                            room_id=room.snes_room_id, room_heated=room.heated,
                        ),
                        door_locks=door_locks,
                        room_id=room.snes_room_id,
                    )
                    if lk.ok:
                        best_lk = lk
                        break
                    last_fail = lk.missing
                if best_lk is not None:
                    door_unlock_costs[nid] = best_lk
                else:
                    door_lock_failures[nid] = last_fail or ("locked_door",)
            elif node.node_type == "item":
                obs = states_by_node[nid][0][0]
                lk = self._eval_node_locks(
                    node,
                    _EvalCtx(
                        inv, obs, initial_unlocked, entry_node_id,
                        room_id=room.snes_room_id, room_heated=room.heated,
                    ),
                    door_locks=None,
                    room_id=room.snes_room_id,
                )
                if not lk.ok:
                    item_lock_failures[nid] = lk.missing

        all_exit_doors = frozenset(
            nid for nid, n in room.nodes.items()
            if n.node_type in _DOOR_NODE_TYPES or (n.node_type == "utility" and nid == entry_node_id)
        )

        reachable_nodes: dict[int, NodeReach] = {}
        blocked_nodes: dict[int, tuple[str, ...]] = {}

        for nid, node in room.nodes.items():
            if nid not in states_by_node:
                continue
            if nid in door_lock_failures:
                blocked_nodes[nid] = door_lock_failures[nid]
                continue
            if nid in item_lock_failures:
                blocked_nodes[nid] = item_lock_failures[nid]
                continue

            obs, (e_dmg, h_f, m_c, s_c, pb_c, s_names) = states_by_node[nid][0]
            unlock_extra = door_unlock_costs.get(nid, _EvalResult(ok=True))

            if nid == entry_node_id:
                return_to_entry = True
                return_exit_nodes = tuple(
                    sorted(
                        d for d in door_unlock_costs
                        if room.nodes[d].node_type in {"door", "exit"}
                        and room.nodes[d].node_sub_type.lower() not in {"closed", "closedwall"}
                    )
                )
                can_return = True
            elif (
                return_analysis == "none"
                or (return_analysis == "items" and node.node_type != "item")
            ) and not (node.node_type == "item" and door_lock_failures):
                return_to_entry = False
                return_exit_nodes = ()
                can_return = True
            else:
                return_to_entry, return_exit_nodes = self._analyze_return_from(
                    room, nid, states_by_node[nid], inv,
                    entry_node_id=entry_node_id, door_locks=door_locks,
                    initial_unlocked=initial_unlocked,
                    openable_exits=frozenset(
                        d for d in door_unlock_costs
                        if room.nodes[d].node_type in {"door", "exit"}
                        and room.nodes[d].node_sub_type.lower() not in {"closed", "closedwall"}
                    ),
                )
                if node.node_type in _DOOR_NODE_TYPES:
                    can_return = return_to_entry
                else:
                    can_return = return_to_entry or bool(return_exit_nodes)

            if node.node_type == "item" and not can_return:
                if compute_blocked:
                    esc_missing = self._cheapest_missing_path(
                        room, nid, frozenset(d for d in all_exit_doors if d != nid), inv,
                        cleared_obstacles=obs, unlocked_doors=initial_unlocked,
                        entry_node_id=entry_node_id, door_locks=door_locks, check_target_lock=True,
                    )
                    blocked_nodes[nid] = esc_missing if esc_missing else ("no_return_path",)
                else:
                    blocked_nodes[nid] = ("no_return_path",)
                continue

            ammo_out = {
                k: v for k, v in (
                    ("Missile", m_c + unlock_extra.missiles),
                    ("Super", s_c + unlock_extra.supers),
                    ("PowerBomb", pb_c + unlock_extra.power_bombs),
                ) if v > 0
            }
            reachable_nodes[nid] = NodeReach(
                node_id=nid,
                can_return=can_return,
                min_heat_frames=h_f + unlock_extra.heat_frames,
                min_ammo=ammo_out,
                strat_names=s_names,
                obstacles_cleared=obs,
                return_to_entry=return_to_entry,
                return_exit_nodes=return_exit_nodes,
                min_energy_damage=e_dmg + unlock_extra.energy_damage,
            )

        if compute_blocked:
            for nid, node in room.nodes.items():
                if nid in reachable_nodes or nid in blocked_nodes:
                    continue
                if node.node_type not in _DOOR_NODE_TYPES and node.node_type != "item":
                    continue
                fwd_missing = self._cheapest_missing_path(
                    room, entry_node_id, frozenset({nid}), inv,
                    cleared_obstacles=cleared_obstacles, unlocked_doors=initial_unlocked,
                    entry_node_id=entry_node_id, door_locks=door_locks, check_target_lock=True,
                )
                combined = list(fwd_missing or ())
                if node.node_type == "item":
                    esc_missing = self._cheapest_missing_path(
                        room, nid, frozenset(d for d in all_exit_doors if d != nid), inv,
                        cleared_obstacles=cleared_obstacles, unlocked_doors=initial_unlocked,
                        entry_node_id=entry_node_id, door_locks=door_locks, check_target_lock=True,
                    )
                    if esc_missing and _is_basic_friendly_missing(esc_missing):
                        combined.extend(esc_missing)
                blocked_nodes[nid] = _dedup_missing(combined) if combined else ("unreachable",)

        return RoomReachability(room.snes_room_id, entry_node_id, reachable_nodes, blocked_nodes)

    def _analyze_return_from(
        self,
        room: RoomLogicModel,
        node_id: int,
        reached_states: list[tuple[frozenset[str], tuple[int, int, int, int, int, tuple[str, ...]]]],
        inv: InventorySnapshot,
        *,
        entry_node_id: int,
        door_locks: Mapping[int, str] | None,
        initial_unlocked: frozenset[int],
        openable_exits: frozenset[int] | None = None,
    ) -> tuple[bool, tuple[int, ...]]:
        """Return ``(return_to_entry, return_exit_nodes)`` reachable from ``node_id``."""
        return_to_entry = False
        exit_doors: set[int] = set()
        possible_exits = {
            nid for nid, n in room.nodes.items()
            if n.node_type in {"door", "exit"}
            and n.node_sub_type.lower() not in {"closed", "closedwall"}
        }
        target_exits = possible_exits if openable_exits is None else (possible_exits & openable_exits)
        for obs, (e_dmg, h_f, m_c, s_c, pb_c, _) in reached_states[:4]:
            rem_inv = inv.spend(
                heat_frames=h_f,
                energy_damage=e_dmg,
                ammo={"Missile": m_c, "Super": s_c, "PowerBomb": pb_c},
                resource_multiplier=self.resource_multiplier,
            )
            if rem_inv.effective_energy <= 0:
                continue
            ret_map = self._run_room_dijkstra(
                room, node_id, rem_inv,
                cleared_obstacles=obs, initial_unlocked=initial_unlocked, entry_node_id=entry_node_id,
            )
            for (dest_id, dest_obs), (re_dmg, rh_f, rm_c, rs_c, rpb_c, _) in ret_map.items():
                dest_node = room.nodes[dest_id]
                is_entry = dest_id == entry_node_id
                is_exit_door = dest_id in possible_exits
                if not is_entry and not is_exit_door:
                    continue
                if (not is_entry or return_to_entry) and (not is_exit_door or dest_id in exit_doors):
                    continue
                post_inv = rem_inv.spend(
                    heat_frames=rh_f,
                    energy_damage=re_dmg,
                    ammo={"Missile": rm_c, "Super": rs_c, "PowerBomb": rpb_c},
                    resource_multiplier=self.resource_multiplier,
                )
                lk = self._eval_node_locks(
                    dest_node,
                    _EvalCtx(
                        post_inv, dest_obs, initial_unlocked, entry_node_id,
                        room_id=room.snes_room_id, room_heated=room.heated,
                    ),
                    door_locks=door_locks,
                    room_id=room.snes_room_id,
                    is_entry=is_entry,
                )
                if lk.ok:
                    if is_entry:
                        return_to_entry = True
                    if is_exit_door:
                        exit_doors.add(dest_id)
            if return_to_entry and exit_doors >= target_exits:
                break
        return return_to_entry, tuple(sorted(exit_doors))

    def _can_return_from(
        self,
        room: RoomLogicModel,
        node_id: int,
        reached_states: list[tuple[frozenset[str], tuple[int, int, int, int, int, tuple[str, ...]]]],
        inv: InventorySnapshot,
        *,
        entry_node_id: int,
        door_locks: Mapping[int, str] | None,
        initial_unlocked: frozenset[int],
        require_entry_only: bool,
    ) -> bool:
        return_to_entry, return_exit_nodes = self._analyze_return_from(
            room,
            node_id,
            reached_states,
            inv,
            entry_node_id=entry_node_id,
            door_locks=door_locks,
            initial_unlocked=initial_unlocked,
        )
        if require_entry_only:
            return return_to_entry
        return return_to_entry or bool(return_exit_nodes)

    # ------------------------------------------------------------------
    # Live Room Coordinate Matching
    # ------------------------------------------------------------------

    def farm_spots_in_room(
        self,
        room_id: int,
        entry_node_id: int,
        inv: InventorySnapshot,
        *,
        resource: str = "Energy",
        door_locks: Mapping[int, str] | None = None,
    ) -> tuple[FarmSpot, ...]:
        """Return Basic-tier ``farmCycleDrops`` spots at ``entry_node_id`` yielding ``resource``."""
        room = self._get_room(room_id)
        if room is None:
            return ()
        unlocked_doors = frozenset(
            nid
            for nid, nd in room.nodes.items()
            if nd.node_type in _DOOR_NODE_TYPES
            and (door_locks is None or str(door_locks.get(nid, "blue")).lower() == "blue")
        )
        ctx = _EvalCtx(
            inv=inv,
            cleared_obstacles=frozenset(),
            unlocked_doors=unlocked_doors | {int(entry_node_id)},
            entry_node_id=int(entry_node_id),
            ignore_obstacles=True,
            room_id=room.snes_room_id,
            room_heated=room.heated,
        )
        spots: list[FarmSpot] = []
        for strat in room.basic_strats:
            if not strat.farm_cycle_drops:
                continue
            if strat.from_node != entry_node_id:
                continue
            ev = self._eval_and(strat.requires, ctx)
            if not ev.ok:
                continue
            expected = 0.0
            for enemy_name, count in strat.farm_cycle_drops:
                einfo = self._enemies.get(enemy_name)
                if einfo is not None:
                    expected += count * einfo.expected_drop_yield(resource)
            if expected <= 0.0:
                continue
            spots.append(
                FarmSpot(
                    room_id=room.snes_room_id,
                    from_node=strat.from_node,
                    to_node=strat.to_node,
                    strat_name=strat.name,
                    resource=resource,
                    enemies=strat.farm_cycle_drops,
                    expected_yield=round(expected, 4),
                    cycle_frames=strat.cycle_frames,
                )
            )
        spots.sort(key=lambda sp: (-sp.expected_yield, sp.cycle_frames, sp.strat_name))
        return tuple(spots)

    @staticmethod
    def _infer_door_orientation(
        bx: int, by: int, *, width: int, height: int, cluster_w: int = 1, cluster_h: int = 1
    ) -> str | None:
        lx, ly = bx % 16, by % 16
        dist_left, dist_right, dist_up, dist_down = lx, 15 - lx, ly, 15 - ly
        if cluster_h > cluster_w:
            return "left" if dist_left <= dist_right else "right"
        if cluster_w > cluster_h:
            return "up" if dist_up <= dist_down else "down"
        if bx <= 1:
            return "left"
        if width > 0 and bx >= width - 2:
            return "right"
        if by <= 1:
            return "up"
        if height > 0 and by >= height - 2:
            return "down"
        return min((dist_left, "left"), (dist_right, "right"), (dist_up, "up"), (dist_down, "down"))[1]

    @staticmethod
    def _expected_door_block(node: NodeModel) -> tuple[float, float]:
        if not node.screen_cells:
            return (0.0, 0.0)
        xs = [sx for sx, _ in node.screen_cells]
        ys = [sy for _, sy in node.screen_cells]
        orient = node.door_orientation
        if orient == "left":
            sx = min(xs)
            ys_at = [y for x, y in node.screen_cells if x == sx]
            return (sx * 16.0 + 0.5, (sum(ys_at) / len(ys_at)) * 16.0 + 8.0)
        if orient == "right":
            sx = max(xs)
            ys_at = [y for x, y in node.screen_cells if x == sx]
            return (sx * 16.0 + 15.0, (sum(ys_at) / len(ys_at)) * 16.0 + 8.0)
        if orient == "up":
            sy = min(ys)
            xs_at = [x for x, y in node.screen_cells if y == sy]
            return ((sum(xs_at) / len(xs_at)) * 16.0 + 8.0, sy * 16.0 + 0.5)
        if orient == "down":
            sy = max(ys)
            xs_at = [x for x, y in node.screen_cells if y == sy]
            return ((sum(xs_at) / len(xs_at)) * 16.0 + 8.0, sy * 16.0 + 15.0)
        return ((sum(xs) / len(xs)) * 16.0 + 8.0, (sum(ys) / len(ys)) * 16.0 + 8.0)

    def _score_door_candidate(self, node: NodeModel, bx: int, by: int, inferred_orient: str | None) -> float:
        sx, sy = bx // 16, by // 16
        score = 0.0
        if (sx, sy) in node.screen_cells:
            score += 1000.0
        elif node.screen_cells:
            score -= 200.0 * min(abs(sx - cx) + abs(sy - cy) for cx, cy in node.screen_cells)
        if inferred_orient is not None and node.door_orientation is not None:
            score += 500.0 if node.door_orientation == inferred_orient else -500.0
        elif node.door_orientation is None:
            score -= 300.0
        ex, ey = self._expected_door_block(node)
        return score - math.hypot(bx - ex, by - ey)

    def door_targets_from_clip(
        self, room_id: int, clip: np.ndarray, bts: np.ndarray
    ) -> dict[int, tuple[int, int]]:
        """Scan live $7F clipdata for 0x9 door clusters and match each to its NodeModel."""
        room = self._get_room(room_id)
        if room is None:
            return {}
        arr = np.asarray(clip)
        if arr.ndim != 2 or arr.size == 0:
            return {}
        height, width = arr.shape
        tile_types = ((arr.astype(np.int64) >> 12) & 0xF) if int(arr.max()) > 15 else (arr.astype(np.int64) & 0xF)
        bts_arr = np.asarray(bts) if (bts is not None and np.asarray(bts).shape == arr.shape) else None

        visited = np.zeros((height, width), dtype=bool)
        clusters: list[list[tuple[int, int]]] = []
        ys, xs = np.where(tile_types == 0x9)
        for y0, x0 in zip(ys.tolist(), xs.tolist()):
            if visited[y0, x0]:
                continue
            b_val = int(bts_arr[y0, x0]) if bts_arr is not None else 0
            q: deque[tuple[int, int]] = deque([(x0, y0)])
            visited[y0, x0] = True
            comp: list[tuple[int, int]] = []
            while q:
                cx, cy = q.popleft()
                comp.append((cx, cy))
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < width and 0 <= ny < height and not visited[ny, nx] and tile_types[ny, nx] == 0x9:
                        if bts_arr is None or int(bts_arr[ny, nx]) == b_val:
                            visited[ny, nx] = True
                            q.append((nx, ny))
            clusters.append(comp)

        if not clusters:
            return {}

        door_nodes = [n for n in room.nodes.values() if n.node_type in _DOOR_NODE_TYPES and n.door_orientation is not None]
        if not door_nodes:
            door_nodes = [n for n in room.nodes.values() if n.node_type in _DOOR_NODE_TYPES]

        cluster_reps: list[tuple[int, int, str | None]] = []
        for comp in clusters:
            cxs, cys = [p[0] for p in comp], [p[1] for p in comp]
            bx, by = int(round(sum(cxs) / len(cxs))), int(round(sum(cys) / len(cys)))
            orient = self._infer_door_orientation(
                bx, by, width=width, height=height,
                cluster_w=max(cxs) - min(cxs) + 1, cluster_h=max(cys) - min(cys) + 1,
            )
            cluster_reps.append((bx, by, orient))

        pairs = [
            (self._score_door_candidate(node, bx, by, orient), c_idx, node.node_id)
            for c_idx, (bx, by, orient) in enumerate(cluster_reps)
            for node in door_nodes
        ]
        pairs.sort(key=lambda t: (-t[0], t[1], t[2]))
        assigned_c: set[int] = set()
        assigned_n: set[int] = set()
        result: dict[int, tuple[int, int]] = {}
        for sc, c_idx, nid in pairs:
            if c_idx in assigned_c or nid in assigned_n or sc < 0.0:
                continue
            assigned_c.add(c_idx)
            assigned_n.add(nid)
            result[nid] = (cluster_reps[c_idx][0], cluster_reps[c_idx][1])
        return result

    def match_door_node(
        self, room_id: int, *, bx: int, by: int, width: int, height: int, door_ptr: int | None = None
    ) -> int | None:
        """Match a live door position (and optional SNES/ROM door pointer) to a NodeModel ID."""
        room = self._get_room(room_id)
        if room is None:
            return None
        door_nodes = [n for n in room.nodes.values() if n.node_type in _DOOR_NODE_TYPES]
        if not door_nodes:
            return None

        if door_ptr is not None:
            ptr16 = int(door_ptr) & 0xFFFF
            exact = [n for n in door_nodes if n.door_ptr == ptr16 or n.node_address == int(door_ptr)]
            if len(exact) == 1:
                return exact[0].node_id

        orient = self._infer_door_orientation(bx, by, width=width, height=height)
        return max(door_nodes, key=lambda n: (self._score_door_candidate(n, bx, by, orient), -n.node_id)).node_id

    def match_item_node(
        self, room_id: int, *, bx: int, by: int, width: int, height: int
    ) -> int | None:
        """Match a live item block coordinate to its sm-json-data item NodeModel ID."""
        room = self._get_room(room_id)
        if room is None:
            return None
        item_nodes = [n for n in room.nodes.values() if n.node_type == "item"]
        if not item_nodes:
            return None
        if len(item_nodes) == 1:
            return item_nodes[0].node_id

        if room.item_coords_blocks:
            best_nid, best_dist = None, float("inf")
            for n in item_nodes:
                if (coords := room.item_coords_blocks.get(n.node_id)) is not None:
                    d = math.hypot(bx - coords[0], by - coords[1])
                    if d < best_dist:
                        best_nid, best_dist = n.node_id, d
            if best_nid is not None and (best_dist <= 8.0 or len(room.item_coords_blocks) == len(item_nodes)):
                return best_nid

        sx, sy = bx // 16, by // 16
        in_screen = [n for n in item_nodes if (sx, sy) in n.screen_cells]
        pool = in_screen if in_screen else item_nodes
        return min(
            pool,
            key=lambda n: (
                min((math.hypot(bx - (cx * 16 + 8), by - (cy * 16 + 8)) for cx, cy in n.screen_cells), default=float("inf")),
                n.node_id,
            ),
        ).node_id
