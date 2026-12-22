"""Route economy gates (Rule 5) and 14-VOD ShinyZeni reference envelopes.

Single source of truth for:
1. Downstream resource thresholds that PRKD rooms pay for (energy, missiles,
   Supers, Power Bombs), so skills do not bury them as local constants and
   ``splice bank diff`` / ``chain`` can flag every gate crossing automatically.
2. Programmatic access to the 14-run ShinyZeni Any% ledger
   (``docs/research/zeni_ammo_ledger.csv``, rows 2-202), giving every skill,
   bank report, farm atlas, and VOD tracer the 14-run median stock, room RTA,
   spread (deterministic vs variable), farm frequency, and fastest VOD clip.
"""

from __future__ import annotations

import csv
import functools
import statistics
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from super_metroid.paths import GAME_DIR

ZENI_LEDGER_CSV = GAME_DIR / "docs" / "research" / "zeni_ammo_ledger.csv"

# ---------------------------------------------------------------------------
# Route economy thresholds (PRKD Clean track, AGENTS.md Rule 5)
# ---------------------------------------------------------------------------

# Below 30 HP every enemy drop rolls Energy only (starves R74/R83 Super drops).
LOW_ENERGY_DROP_CUTOFF = 30

# R44 Alpha PB -> R53 Phantoon: entering Phantoon <50 HP forces low-entry fight (+1,955f).
R44_ALPHA_MIN_EXIT_HP = 50
R52_SUPER_EYE_MIN_S = 2
R53_PHANTOON_LOW_ENTRY_HP = 50
R53_PHANTOON_MIN_EXIT_HP = 150
R53_PHANTOON_MIN_EXIT_M = 5

# R58 Attic -> R62 Bowling (-120 HP) -> R66 Kihunter return.
R58_ATTIC_LOCKED_SAFE_HP = 180   # survives R60 (-10) + R62 (-120) -> E50 at R66 (no farm)
R58_ATTIC_RELAXED_EXIT_HP = 135  # opt-in relaxed floor
R58_ATTIC_KEEP_S = 1             # keep >=1 Super so Select still cycles three weapons
R66_KIHUNTER_DIRECT_HP = 45      # unlocked blue-hatch shortcut floor
R66_KIHUNTER_DIRECT_PB = 2
R66_KIHUNTER_LOCKED_HP = 50      # locked return floor to skip energy search
R82_ICE_GATE_MIN_S = 1           # R83 Ice gate green door needs >=1 Super (Zeela fallback ~+432f)

# R92-R100 Upper Norfair / Bat Cave.
R96_BAT_CAVE_SKIP_FARM_S = 1
R96_BAT_CAVE_SKIP_FARM_M = 5
# Pass 6 stock checkpoints. Flag departures without assuming a fixed frame cost.
R100_RIDLEY_MIN_M = 3
R100_RIDLEY_MIN_S = 9

# R115-R118 Lower Norfair gauntlet.
R117_RED_KIHUNTER_ECHO_PB = 3    # 2 PBs in shaft + 1 PB for R118 floor
R118_WASTELAND_KZAN_HP = 100     # Kzan boost saves ~233f
R118_WASTELAND_FLOOR_PB = 1

# R142-R178 Kraid -> Maridia -> Landing Site Gunship skip.
KRAID_PIT_RISE_HP = 56
R142_KRAID_EXIT_S = 4
R158_BOTWOON_FAST_S = 6
# Pass 6 spends one Super at Warehouse Entrance (149) and one at Crab Shaft (155).
R146_BABY_KRAID_TARGET_S = R158_BOTWOON_FAST_S + 2
R163_DRAYGON_EXIT_S = 3
R165_COLOSSEUM_SPARK_HP = 75
R172_EVEREST_CRAB_SPARK_HP = 88  # crab spark saves ~239f
R172_EVEREST_SPARK_TIMER = 35
R178_SHIP_SKIP_HP = 65           # skips 1,000f+ Gunship refill
R178_SHIP_SKIP_S = 2


@dataclass(frozen=True)
class EconomyGate:
    """One downstream threshold checked at the exit of ``after_row`` (leading into ``target_row``)."""

    after_row: int
    target_row: int
    name: str
    requirement: str
    cost_f: int
    check: Callable[[int, int, int, int], bool]


PRKD_GATES: tuple[EconomyGate, ...] = (
    EconomyGate(
        after_row=44, target_row=53, name="alpha_phantoon_hp",
        requirement=f"E>={R44_ALPHA_MIN_EXIT_HP}", cost_f=1955,
        check=lambda e, _m, _s, _pb: e >= R44_ALPHA_MIN_EXIT_HP,
    ),
    EconomyGate(
        after_row=51, target_row=52, name="ws_super_eye",
        requirement=f"S>={R52_SUPER_EYE_MIN_S}", cost_f=211,
        check=lambda _e, _m, s, _pb: s >= R52_SUPER_EYE_MIN_S,
    ),
    EconomyGate(
        after_row=52, target_row=53, name="phantoon_healthy_entry",
        requirement=f"E>={R53_PHANTOON_LOW_ENTRY_HP}", cost_f=1955,
        check=lambda e, _m, _s, _pb: e >= R53_PHANTOON_LOW_ENTRY_HP,
    ),
    EconomyGate(
        after_row=58, target_row=66, name="attic_no_r66_farm",
        requirement=f"E>={R58_ATTIC_LOCKED_SAFE_HP}, S>={R58_ATTIC_KEEP_S}", cost_f=169,
        check=lambda e, _m, s, _pb: e >= R58_ATTIC_LOCKED_SAFE_HP and s >= R58_ATTIC_KEEP_S,
    ),
    EconomyGate(
        after_row=65, target_row=66, name="kihunter_direct",
        requirement=f"E>={R66_KIHUNTER_LOCKED_HP}, PB>={R66_KIHUNTER_DIRECT_PB}", cost_f=169,
        check=lambda e, _m, _s, pb: e >= R66_KIHUNTER_LOCKED_HP and pb >= R66_KIHUNTER_DIRECT_PB,
    ),
    EconomyGate(
        after_row=69, target_row=74, name="below_spazer_super_drop",
        requirement=f"E>={LOW_ENERGY_DROP_CUTOFF}", cost_f=334,
        check=lambda e, _m, _s, _pb: e >= LOW_ENERGY_DROP_CUTOFF,
    ),
    EconomyGate(
        after_row=82, target_row=83, name="ice_gate_super",
        requirement=f"S>={R82_ICE_GATE_MIN_S}", cost_f=432,
        check=lambda _e, _m, s, _pb: s >= R82_ICE_GATE_MIN_S,
    ),
    EconomyGate(
        after_row=95, target_row=96, name="bat_cave_skip_farm",
        requirement=f"S>={R96_BAT_CAVE_SKIP_FARM_S} or M>={R96_BAT_CAVE_SKIP_FARM_M}", cost_f=513,
        check=lambda _e, m, s, _pb: s >= R96_BAT_CAVE_SKIP_FARM_S or m >= R96_BAT_CAVE_SKIP_FARM_M,
    ),
    EconomyGate(
        after_row=100, target_row=122, name="bat_cave_ridley_stock",
        requirement=f"M>={R100_RIDLEY_MIN_M}, S>={R100_RIDLEY_MIN_S}", cost_f=0,
        check=lambda _e, m, s, _pb: m >= R100_RIDLEY_MIN_M and s >= R100_RIDLEY_MIN_S,
    ),
    EconomyGate(
        after_row=116, target_row=117, name="red_kihunter_echo",
        requirement=f"PB>={R117_RED_KIHUNTER_ECHO_PB}", cost_f=130,
        check=lambda _e, _m, _s, pb: pb >= R117_RED_KIHUNTER_ECHO_PB,
    ),
    EconomyGate(
        after_row=117, target_row=118, name="wasteland_kzan_boost",
        requirement=f"E>={R118_WASTELAND_KZAN_HP}, PB>={R118_WASTELAND_FLOOR_PB}", cost_f=233,
        check=lambda e, _m, _s, pb: e >= R118_WASTELAND_KZAN_HP and pb >= R118_WASTELAND_FLOOR_PB,
    ),
    EconomyGate(
        after_row=142, target_row=158, name="kraid_botwoon_stock",
        requirement=f"S>={R142_KRAID_EXIT_S}", cost_f=0,
        check=lambda _e, _m, s, _pb: s >= R142_KRAID_EXIT_S,
    ),
    EconomyGate(
        after_row=146, target_row=158, name="baby_kraid_supers",
        requirement=f"S>={R146_BABY_KRAID_TARGET_S}", cost_f=300,
        check=lambda _e, _m, s, _pb: s >= R146_BABY_KRAID_TARGET_S,
    ),
    EconomyGate(
        after_row=157, target_row=158, name="botwoon_fast_supers",
        requirement=f"S>={R158_BOTWOON_FAST_S}", cost_f=400,
        check=lambda _e, _m, s, _pb: s >= R158_BOTWOON_FAST_S,
    ),
    EconomyGate(
        after_row=163, target_row=165, name="draygon_post_stock",
        requirement=f"E>={R165_COLOSSEUM_SPARK_HP}, S>={R163_DRAYGON_EXIT_S}", cost_f=250,
        check=lambda e, _m, s, _pb: e >= R165_COLOSSEUM_SPARK_HP and s >= R163_DRAYGON_EXIT_S,
    ),
    EconomyGate(
        after_row=171, target_row=172, name="everest_crab_spark",
        requirement=f"E>={R172_EVEREST_CRAB_SPARK_HP}", cost_f=239,
        check=lambda e, _m, _s, _pb: e >= R172_EVEREST_CRAB_SPARK_HP,
    ),
    EconomyGate(
        after_row=177, target_row=178, name="gunship_skip",
        requirement=f"E>={R178_SHIP_SKIP_HP}, S>={R178_SHIP_SKIP_S}", cost_f=1012,
        check=lambda e, _m, s, _pb: e >= R178_SHIP_SKIP_HP and s >= R178_SHIP_SKIP_S,
    ),
)

_GATES_BY_ROW: dict[int, tuple[EconomyGate, ...]] = {}
for _g in PRKD_GATES:
    _GATES_BY_ROW[_g.after_row] = (*_GATES_BY_ROW.get(_g.after_row, ()), _g)


def gates_after(row: int) -> tuple[EconomyGate, ...]:
    """Economy gates evaluated on the exit of ``row``."""
    return _GATES_BY_ROW.get(row, ())


def missed_gates(row: int, e: int, m: int, s: int, pb: int) -> list[EconomyGate]:
    """Return every gate after ``row`` that ``(e, m, s, pb)`` fails."""
    return [g for g in gates_after(row) if not g.check(e, m, s, pb)]


def gate_warnings(row: int, e: int, m: int, s: int, pb: int) -> list[str]:
    """Human-readable warning tags for any economy gate missed at ``row`` exit."""
    return [
        f"!GATE R{g.target_row:03d} {g.name} ({g.requirement}, "
        + (f"~+{g.cost_f}f)" if g.cost_f else "monitor only)")
        for g in missed_gates(row, e, m, s, pb)
    ]


def gate_cost(row: int, state: Any) -> float:
    """Sum of estimated downstream frame penalties for gates missed by ``state`` after ``row``.

    Accepts a :class:`SuperMetroidState` or a ``(e, m, s, pb)`` tuple. Suitable for
    use inside :func:`super_metroid.routes.skills.race.best_line`.
    """
    if isinstance(state, tuple):
        e, m, s, pb = state
    else:
        e, m, s, pb = state.health, state.missiles, state.super_missiles, state.power_bombs
    return float(sum(g.cost_f for g in missed_gates(row, e, m, s, pb)))


# ---------------------------------------------------------------------------
# Multi-VOD ShinyZeni ledger reference (docs/research/zeni_ammo_ledger.csv)
# ---------------------------------------------------------------------------

WR_VOD_ID = "NmMx9s-77Qo"


def _percentile(sorted_vals: list[float], p: float) -> float:
    idx = (len(sorted_vals) - 1) * p
    lo = int(idx)
    hi = min(len(sorted_vals) - 1, lo + 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)


@dataclass(frozen=True)
class ZeniRowStats:
    """Aggregated multi-VOD ShinyZeni stats for one PRKD route row."""

    row: int
    room: str
    runs: int
    rta_median_s: float | None
    rta_min_s: float | None
    rta_max_s: float | None
    in_median: tuple[float, float, float, float]
    out_median: tuple[float, float, float, float]
    spent_median: tuple[float, float, float]
    got_median: tuple[float, float, float, float]
    damage_median: float
    farm_hits: tuple[int, int, int, int]  # (E, M, S, PB) runs with got > 0
    vod_times: tuple[tuple[str, float, float | None], ...]  # (vod_id, vod_t_s, rta_s)
    rta_p10_s: float | None = None
    rta_p25_s: float | None = None
    rta_p75_s: float | None = None
    rta_p90_s: float | None = None
    rta_std_s: float | None = None
    wr_rta_s: float | None = None

    @property
    def rta_spread_s(self) -> float:
        if self.rta_min_s is None or self.rta_max_s is None:
            return 0.0
        return self.rta_max_s - self.rta_min_s

    @property
    def rta_trimmed_spread_s(self) -> float:
        """Robust p90 - p10 spread (immune to single-run flubs across 25+ VODs)."""
        if self.rta_p10_s is not None and self.rta_p90_s is not None:
            return self.rta_p90_s - self.rta_p10_s
        return self.rta_spread_s

    @property
    def wr_luck_s(self) -> float | None:
        """``WR - median`` in seconds (negative = WR got lucky RNG; positive = WR slower than median)."""
        if self.wr_rta_s is None or self.rta_median_s is None:
            return None
        return self.wr_rta_s - self.rta_median_s

    @property
    def variability(self) -> str:
        """Classify room execution spread across the Zeni VOD corpus (using p90-p10)."""
        sp = self.rta_trimmed_spread_s
        if sp <= 1.0:
            return "deterministic"
        if sp <= 3.0:
            return "moderate"
        return "variable"

    def fastest_vod(self) -> tuple[str, float, float] | None:
        """``(vod_id, vod_t_s, rta_s)`` of the fastest timed Zeni run for this row."""
        timed = [(vid, t, rta) for vid, t, rta in self.vod_times if rta is not None]
        return min(timed, key=lambda item: item[2]) if timed else None

    def slowest_vod(self) -> tuple[str, float, float] | None:
        """``(vod_id, vod_t_s, rta_s)`` of the slowest timed Zeni run for this row."""
        timed = [(vid, t, rta) for vid, t, rta in self.vod_times if rta is not None]
        return max(timed, key=lambda item: item[2]) if timed else None

    def stock_str(self, side: str = "out") -> str:
        vals = self.in_median if side == "in" else self.out_median
        return "/".join(f"{v:g}" for v in vals)

    def stock_delta(self, e: int, m: int, s: int, pb: int, *, side: str = "out") -> tuple[float, float, float, float]:
        ref = self.in_median if side == "in" else self.out_median
        return (e - ref[0], m - ref[1], s - ref[2], pb - ref[3])


@functools.lru_cache(maxsize=4)
def load_zeni_ledger(csv_path: Path = ZENI_LEDGER_CSV) -> dict[int, ZeniRowStats]:
    """Load per-row multi-VOD ShinyZeni stats from ``zeni_ammo_ledger.csv``."""
    if not csv_path.exists():
        return {}
    by_row: dict[int, list[dict[str, str]]] = defaultdict(list)
    with csv_path.open(newline="") as fh:
        for rec in csv.DictReader(fh):
            if rec.get("prev_matched") == "1":
                by_row[int(rec["row"])].append(rec)

    out: dict[int, ZeniRowStats] = {}
    for row, grp in sorted(by_row.items()):
        rtas = sorted(float(r["rta_s"]) for r in grp if r.get("rta_s"))
        med = lambda key: float(statistics.median(int(r[key]) for r in grp))  # noqa: E731
        hits = tuple(sum(1 for r in grp if int(r[f"got_{k}"]) > 0) for k in ("E", "M", "S", "PB"))
        vod_times = tuple(
            (r["vod"], float(r["vod_t"]), float(r["rta_s"]) if r.get("rta_s") else None)
            for r in grp
        )
        wr_rta = next((rta for vid, _, rta in vod_times if vid == WR_VOD_ID and rta is not None), None)
        out[row] = ZeniRowStats(
            row=row,
            room=grp[0]["room"],
            runs=len(grp),
            rta_median_s=statistics.median(rtas) if rtas else None,
            rta_min_s=rtas[0] if rtas else None,
            rta_max_s=rtas[-1] if rtas else None,
            in_median=(med("in_E"), med("in_M"), med("in_S"), med("in_PB")),
            out_median=(med("out_E"), med("out_M"), med("out_S"), med("out_PB")),
            spent_median=(med("spent_M"), med("spent_S"), med("spent_PB")),
            got_median=(med("got_E"), med("got_M"), med("got_S"), med("got_PB")),
            damage_median=med("damage"),
            farm_hits=hits,  # type: ignore[arg-type]
            vod_times=vod_times,
            rta_p10_s=_percentile(rtas, 0.10) if rtas else None,
            rta_p25_s=_percentile(rtas, 0.25) if rtas else None,
            rta_p75_s=_percentile(rtas, 0.75) if rtas else None,
            rta_p90_s=_percentile(rtas, 0.90) if rtas else None,
            rta_std_s=statistics.stdev(rtas) if len(rtas) >= 2 else (0.0 if rtas else None),
            wr_rta_s=wr_rta,
        )
    return out
