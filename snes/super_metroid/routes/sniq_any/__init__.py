"""Sniq Any% (#3653M, KRDP) Clean live-skill route package on snes9x.

Implements the KRDP (Kraid -> Ridley -> Draygon -> Phantoon -> Mother Brain)
TAS World Record route (197 crossings, 21 pickups) using read-only RAM and
save/restore lookahead (``tas_follow`` + ``beam``), reusing verified opening
skills through Green Brinstar Main Shaft and adding KRDP-specific room skills.
"""

from __future__ import annotations

from super_metroid.paths import GAME_DIR, RECORDINGS_DIR, SCRATCH_STATE_DIR

ROUTE_PLAN_PATH = GAME_DIR / "docs" / "routes" / "sniq_any_route.json"
PROFILE_PATH = GAME_DIR / "policies" / "route_profiles" / "sniq_any_v1.json"
ORACLE_SERIES_PATH = RECORDINGS_DIR / "speed_benchmarks" / "sniq_any_lsnes" / "oracle" / "series.jsonl"
SLICES_DIR = GAME_DIR / "routes" / "sniq_any" / "slices"
RECORDING_DIR = RECORDINGS_DIR / "speed_benchmarks" / "sniq_any_v1"
SCRATCH_DIR = SCRATCH_STATE_DIR / "sniq_any_v1"

__all__ = [
    "ORACLE_SERIES_PATH",
    "PROFILE_PATH",
    "RECORDING_DIR",
    "ROUTE_PLAN_PATH",
    "SCRATCH_DIR",
    "SLICES_DIR",
]
