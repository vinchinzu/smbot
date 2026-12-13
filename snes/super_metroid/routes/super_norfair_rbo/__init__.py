"""Super Norfair v1.1 — HELL Mode RBO Clean live-skill route package.

Targets Kenny Cason's (Kentroid's) Super Norfair v1.1 ROM hack on the
``HELL`` heat preset in Reverse Boss Order (Ridley -> Draygon -> Phantoon ->
Kraid -> Mother Brain -> Escape), using read-only RAM and save/restore
lookahead (zero RAM writes, zero illegal opposing D-pad frames).

Hack specifics (v1.1, HELL preset):
- Ceres is skipped: New Game starts directly on Landing Site (0x91F8).
- Every region drains energy continuously (Crateria/Blue 1.3 E/s, Green 2.48,
  Pink 3.65, Red 4.83, Kraid 6.0, Upper Norfair 10.0, Lower Norfair 20.0,
  Wrecked Ship 12.0, Maridia 15.0, Tourian 20.0).
- Varia Suit is removed from 0xA6E2 and moved to Bomb Torizo Room (0x9804)
  during Zebes Escape (event 0x0E); Gravity Suit grants water movement only.
- Shinesparks consume 0 energy; Spazer + Plasma stack.
- New Energy Recharge Stations in Blue Brinstar E-Tank Room (0x9F64) and
  Ceres Flat Room (0xE06B); extra Energy Tank in Dust Torizo Room (0xDC65).
"""

from __future__ import annotations

from typing import Any

from retro_harness.env import make_env
from super_metroid.paths import (
    GAME_DIR,
    RECORDINGS_DIR,
    SUPER_NORFAIR_GAME,
    SUPER_NORFAIR_INTEGRATION_DIR,
    SUPER_NORFAIR_ROM,
)

ROUTE_PLAN_PATH = GAME_DIR / "docs" / "routes" / "super_norfair_rbo_route.json"
PROFILE_PATH = GAME_DIR / "policies" / "route_profiles" / "super_norfair_rbo_v1.json"
RECORDING_DIR = RECORDINGS_DIR / "speed_benchmarks" / "super_norfair_rbo_v1"
SCRATCH_DIR = SUPER_NORFAIR_INTEGRATION_DIR / "scratch" / "super_norfair_rbo_v1"

# Strict RBO boss bit sequence (area boss flags in $7E:D828..D82F).
RBO_BOSS_ORDER: tuple[str, ...] = ("ridley", "draygon", "phantoon", "kraid")


def make_super_norfair_env(*, render_mode: str = "rgb_array") -> Any:
    """Create a stock snes9x stable-retro env for Super Norfair with ``rom_path`` set."""
    if not SUPER_NORFAIR_ROM.is_file():
        raise FileNotFoundError(
            f"Missing Super Norfair ROM: {SUPER_NORFAIR_ROM}\n"
            "Run: uv run python snes/super_metroid/scripts/setup_super_norfair_rom.py"
        )
    env = make_env(SUPER_NORFAIR_GAME, "NONE", GAME_DIR, render_mode=render_mode)
    # Attach resolved ROM path so beam.py, tas_follow.py, and combat search
    # workers load SuperMetroid_SuperNorfair.sfc instead of vanilla.
    env.rom_path = str(SUPER_NORFAIR_ROM.resolve())
    return env


__all__ = [
    "PROFILE_PATH",
    "RBO_BOSS_ORDER",
    "RECORDING_DIR",
    "ROUTE_PLAN_PATH",
    "SCRATCH_DIR",
    "make_super_norfair_env",
]
