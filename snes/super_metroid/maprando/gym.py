"""Room gym: practise any room, with any items, without playing a seed up to it.

A door transition that has just begun is a door to anywhere: overwrite its destination
(``$078D``), the inventory and the progress bits, and the ROM loads that room as if Samus
had walked in. ``sweep`` does this for every door at several loadouts, then tries each exit
and item that Basic logic calls reachable, through up to three tiers:

- ``controller``: the no-search controller alone, as live play uses it;
- ``bank``: then stored solutions (:mod:`super_metroid.maprando.solution_bank`);
- ``search``: then beam search, storing whatever clears.

The warp writes RAM, so nothing here is ever a tape. A solution found here is still only
inputs, and a run that uses it re-checks it from its own power-on state.

    G="python -m super_metroid.maprando.gym"
    $G sweep --tier bank --out A.jsonl          # score every edge
    $G report B.jsonl --baseline A.jsonl        # worst rooms, and what changed
    $G sweep --tier search --failed-in A.jsonl  # solve the failures into the bank
    $G import TAPE.npz ...                      # seed the bank from banked runs
    $G transfer TAPE.npz ...                    # can the bank clear their slow steps?
    $G stats
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import multiprocessing as mp
import os
from pathlib import Path
import queue
import random
import time
from typing import Any

import numpy as np

from super_metroid import ram
from super_metroid.maprando import combat_adapter, runner, skills
from super_metroid.maprando.ledger import FailureCase, load_cases
from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex, normalize_preset_name
from super_metroid.maprando.skill_index import MockLoadout, apply_mock_loadout
from super_metroid.maprando.solution_bank import (
    DEFAULT_BANK_PATH,
    EdgeKey,
    SolutionBank,
    capture_solution,
    import_tape,
    try_bank,
    walk_tape,
)

GAME_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = GAME_DIR.parents[1]
GYM_DIR = GAME_DIR / "recordings" / "maprando_gym"
DEFAULT_ROM = REPO_DIR / "roms" / "maprando" / "seed_5" / "maprando_basic_seed5.sfc"
DEFAULT_TEMPLATE_TAPE = GAME_DIR / "recordings" / "maprando_bench" / "seed5_guided" / "seed5_clean.npz"

_GS_DOOR_START = 9
_ADDR_ELEVATOR_STATUS = 0x0E18
_ARRIVAL_SETTLE_FRAMES = 2  # what a real crossing idles before the next step starts
_TIERS = ("controller", "bank", "search")
_EARLY = ("Varia", "Morph", "Bombs")
_SPACE = (*_EARLY, "Gravity", "SpaceJump")

LOADOUTS: dict[str, MockLoadout] = {
    "start": MockLoadout(),  # what every seed has at power-on: nothing
    "morph": MockLoadout(items=("Morph", "Bombs"), energy=99, max_energy=99, missiles=10, max_missiles=10),
    "early": MockLoadout(
        items=_EARLY, energy=199, max_energy=199, missiles=10, max_missiles=10,
        supers=5, max_supers=5, power_bombs=5, max_power_bombs=5,
    ),
    "ice": MockLoadout(
        items=_EARLY, beams=("Ice",), energy=199, max_energy=199, missiles=15, max_missiles=15,
        supers=5, max_supers=5, power_bombs=5, max_power_bombs=5,
    ),
    "speed": MockLoadout(
        items=(*_EARLY, "HiJump", "SpeedBooster"), energy=299, max_energy=299, missiles=15, max_missiles=15,
        supers=5, max_supers=5, power_bombs=5, max_power_bombs=5,
    ),
    "suitless": MockLoadout(
        items=(*_EARLY, "HiJump", "SpeedBooster", "SpringBall", "Grapple", "XRayScope"),
        beams=("Ice", "Charge"), energy=399, max_energy=399, missiles=25, max_missiles=25,
        supers=10, max_supers=10, power_bombs=15, max_power_bombs=15,
    ),
    "hard_mid": MockLoadout(
        items=(*_EARLY, "HiJump", "SpeedBooster", "SpringBall", "Grapple", "XRayScope"),
        beams=("Ice", "Charge"), energy=299, max_energy=299, missiles=20, max_missiles=20,
        supers=10, max_supers=10, power_bombs=15, max_power_bombs=15,
    ),
    "insane_low": MockLoadout(
        items=("Morph", "Bombs", "HiJump", "SpeedBooster", "SpringBall", "Grapple", "XRayScope"),
        beams=("Ice", "Charge"), energy=99, max_energy=99, reserve_energy=100, max_reserve_energy=100,
        missiles=15, max_missiles=15, supers=10, max_supers=10, power_bombs=15, max_power_bombs=15,
        reserve_mode=1,
    ),
    "insane_mid": MockLoadout(
        items=(*_EARLY, "HiJump", "SpeedBooster", "SpringBall", "Grapple", "XRayScope"),
        beams=("Ice", "Charge", "Wave"), energy=199, max_energy=199, reserve_energy=100, max_reserve_energy=100,
        missiles=20, max_missiles=20, supers=10, max_supers=10, power_bombs=15, max_power_bombs=15,
        reserve_mode=1,
    ),
    "insane_cf": MockLoadout(
        items=("Morph", "Bombs", "HiJump", "SpeedBooster", "SpringBall", "Grapple", "XRayScope"),
        beams=("Ice", "Charge", "Wave"), energy=49, max_energy=99, reserve_energy=100, max_reserve_energy=100,
        missiles=15, max_missiles=15, supers=10, max_supers=10, power_bombs=15, max_power_bombs=15,
        reserve_mode=1,
    ),
    "space": MockLoadout(
        items=_SPACE, energy=299, max_energy=299, missiles=10, max_missiles=10,
        supers=5, max_supers=5, power_bombs=5, max_power_bombs=5,
    ),
    "full": MockLoadout(
        items=(*_SPACE, "HiJump", "SpeedBooster", "SpringBall", "ScrewAttack", "Grapple"),
        beams=("Charge", "Ice", "Wave", "Plasma"), energy=599, max_energy=599, missiles=30, max_missiles=30,
        supers=15, max_supers=15, power_bombs=15, max_power_bombs=15,
    ),
}

OBJECTIVE_BOSSES: tuple[str, ...] = ("kraid", "phantoon", "draygon", "ridley")
ENDGAME_BOSSES: tuple[str, ...] = (*OBJECTIVE_BOSSES, "mother_brain")
MINI_BOSSES: tuple[str, ...] = ("bomb_torizo", "spore_spawn", "botwoon", "crocomire", "golden_torizo")
ALL_BOSSES: tuple[str, ...] = (*ENDGAME_BOSSES, *MINI_BOSSES)
BOSS_GROUPS: dict[str, tuple[str, ...]] = {
    "objectives": OBJECTIVE_BOSSES,
    "endgame": ENDGAME_BOSSES,
    "mini": MINI_BOSSES,
    "all": ALL_BOSSES,
}
BOSS_ID_TO_ROOM: dict[str, int] = {meta.boss_id: rid for rid, meta in combat_adapter.BOSS_ROOM_MAP.items()}
# Primary boss entry node first; alternate Map Rando entry doors follow (used with --all-doors).
BOSS_ENTRY_NODES: dict[str, tuple[int, ...]] = {
    "bomb_torizo": (1,),
    "spore_spawn": (2, 1),
    "kraid": (1, 2),
    "phantoon": (1,),
    "botwoon": (1, 2),
    "draygon": (2, 1),
    "crocomire": (2, 1),
    "golden_torizo": (1, 2),
    "ridley": (2, 1),
    "mother_brain": (2,),
}
_DIR_TO_ENTRY_ORIENT: dict[int, str] = {0: "left", 1: "right", 2: "up", 3: "down"}

BOSS_LOADOUTS: dict[str, MockLoadout] = {
    # Exact Seed 5 live step 42 Kraid entry loadout (no Charge, 99 E, 5M, 4S).
    "minimal": MockLoadout(
        items=("Varia", "Gravity", "Morph", "SpaceJump", "ScrewAttack"),
        beams=(),
        energy=99,
        max_energy=99,
        missiles=5,
        max_missiles=5,
        supers=4,
        max_supers=5,
    ),
    # Low E-tanks/ammo + basic Charge beam (no SpaceJump, Grapple, Speed, or high beams).
    "weak": MockLoadout(
        items=("Varia", "Gravity", "Morph", "Bombs", "HiJump"),
        beams=("Charge",),
        energy=399,
        max_energy=399,
        missiles=25,
        max_missiles=25,
        supers=10,
        max_supers=10,
        power_bombs=5,
        max_power_bombs=5,
    ),
    # Mid E-tanks/ammo + Varia/Gravity/SpaceJump + Grapple + Charge/Ice/Spazer.
    "normal": MockLoadout(
        items=("Varia", "Gravity", "Morph", "Bombs", "HiJump", "SpaceJump", "Grapple"),
        beams=("Charge", "Ice", "Spazer"),
        energy=499,
        max_energy=499,
        missiles=40,
        max_missiles=40,
        supers=15,
        max_supers=15,
        power_bombs=10,
        max_power_bombs=10,
    ),
    # Insane+ 1.0 proficiency low-resource / no-Gravity boss loadout.
    "insane_low": MockLoadout(
        items=("Varia", "Morph", "Bombs", "HiJump", "Grapple"),
        beams=("Charge", "Ice"),
        energy=199,
        max_energy=199,
        missiles=15,
        max_missiles=15,
        supers=10,
        max_supers=10,
        power_bombs=5,
        max_power_bombs=5,
    ),
    # Insane+ suitless boss loadout (no Varia, no Gravity, no SpaceJump).
    "insane_suitless": MockLoadout(
        items=("Morph", "Bombs", "HiJump", "Grapple", "SpeedBooster"),
        beams=("Charge", "Ice", "Wave"),
        energy=399,
        max_energy=399,
        reserve_energy=100,
        max_reserve_energy=100,
        missiles=25,
        max_missiles=25,
        supers=15,
        max_supers=15,
        power_bombs=10,
        max_power_bombs=10,
        reserve_mode=1,
    ),
    # High E-tanks/ammo + full beam/movement kit.
    "strong": MockLoadout(
        items=(*_SPACE, "HiJump", "SpeedBooster", "SpringBall", "ScrewAttack", "Grapple"),
        beams=("Charge", "Ice", "Wave", "Plasma"),
        energy=799,
        max_energy=799,
        missiles=60,
        max_missiles=60,
        supers=25,
        max_supers=25,
        power_bombs=15,
        max_power_bombs=15,
    ),
}


@dataclass(frozen=True)
class GymResult:
    """One attempt at one edge."""

    door_ptr: int
    loadout: str
    room_id: int
    room: str
    from_node: int
    to_node: int
    kind: str
    ok: bool
    tier: str
    detail: str
    frames: int
    wall_s: float
    energy_lost: int
    ammo_used: tuple[int, int, int] = (0, 0, 0)
    bank: dict[str, Any] | None = None
    strat_names: tuple[str, ...] = ()

    @property
    def key(self) -> tuple[int, int, int, str]:
        return self.room_id, self.from_node, self.to_node, self.loadout


# ---------------------------------------------------------------------------
# Warping
# ---------------------------------------------------------------------------


def door_group(rom_bytes: bytes, door_ptr: int) -> tuple[int, bool]:
    """``(direction, is_elevator)`` of a bank-$83 door definition."""
    base = 0x10000 + (door_ptr & 0xFFFF)
    return rom_bytes[base + 3] & 3, bool(rom_bytes[base + 2] & 0x80)


def build_templates(rom: Path, tape_path: Path, out_dir: Path) -> dict[tuple[int, bool], bytes]:
    """Save the first door-transition frame of each kind of door seen in a banked tape."""
    from super_metroid.dev.common import make_maprando_env
    from super_metroid.maprando.tape import RouteTape

    tape = RouteTape(tape_path, rom)
    tape.load()
    rom_bytes = rom.read_bytes()
    env = make_maprando_env(rom, skip_dsp=True)
    env.reset()
    found: dict[tuple[int, bool], bytes] = {}
    previous = 0
    for action in tape.frames:
        env.step(action)
        gs = ram.read_wram_u16(env, ram.ADDR_GAME_STATE)
        if gs == _GS_DOOR_START and previous == ram.GS_ORDINARY:
            group = door_group(rom_bytes, ram.read_wram_u16(env, ram.ADDR_DOOR_DEF_PTR))
            found.setdefault(group, env.em.get_state())
            if len(found) == 6:
                break
        previous = gs
    out_dir.mkdir(parents=True, exist_ok=True)
    for (direction, lift), blob in found.items():
        (out_dir / f"dir{direction}{'_lift' if lift else ''}.state").write_bytes(blob)
    env.close()
    return found


def load_templates(rom: Path, tape_path: Path = DEFAULT_TEMPLATE_TAPE) -> dict[tuple[int, bool], bytes]:
    out_dir = GYM_DIR / "templates" / rom.stem
    files = sorted(out_dir.glob("dir*.state"))
    if not files:
        return build_templates(rom, tape_path, out_dir)
    return {(int(f.stem[3]), f.stem.endswith("_lift")): f.read_bytes() for f in files}


class RoomGym:
    """One emulator that can stand Samus in any room."""

    def __init__(self, rom: Path = DEFAULT_ROM, *, warps: bool = True, preset: str = "Basic") -> None:
        from super_metroid.dev.common import make_maprando_env

        self.rom = Path(rom).resolve()
        self.rom_bytes = self.rom.read_bytes()
        self.preset = normalize_preset_name(preset)
        self.templates = load_templates(self.rom) if warps else {}
        self.logic = RoomLogicIndex.load_preset(self.preset)
        self.env = make_maprando_env(self.rom, skip_dsp=True)
        self.env.reset()
        # The fast core offers no RAM writes, which keeps solver runs honest. Only warps add them.
        if warps:
            self.env.data.memory.assign = self._poke

    def _poke(self, address: int, dtype: str, value: int) -> None:
        for i in range(np.dtype(dtype).itemsize):
            self.env.wram[(address & 0x1FFFF) + i] = (value >> (8 * i)) & 0xFF

    def door_ptrs(self) -> list[int]:
        return sorted({
            n.door_ptr for room in self.logic.rooms.values() for n in room.nodes.values()
            if n.door_ptr is not None and door_group(self.rom_bytes, n.door_ptr) in self.templates
        })

    def warp(self, door_ptr: int, loadout: MockLoadout, *, max_frames: int = 900) -> bool:
        """Arrive through ``door_ptr`` with every door open, item present and boss beaten."""
        return self._warp_impl(door_ptr, loadout, boss_bits_map={a: 0xFF for a in range(8)}, max_frames=max_frames)

    def warp_boss(
        self,
        door_ptr: int,
        room_id: int,
        loadout: MockLoadout,
        *,
        rng_wait_frames: int = 0,
        max_frames: int = 900,
    ) -> bool:
        """Arrive through ``door_ptr`` into ``room_id`` with that boss ALIVE and doors unlocked."""
        return self._warp_impl(
            door_ptr,
            loadout,
            boss_bits_map=boss_alive_bitmasks(room_id),
            clear_events=True,
            rng_wait_frames=rng_wait_frames,
            max_frames=max_frames,
        )

    def _warp_impl(
        self,
        door_ptr: int,
        loadout: MockLoadout,
        *,
        boss_bits_map: Mapping[int, int],
        clear_events: bool = False,
        rng_wait_frames: int = 0,
        max_frames: int = 900,
    ) -> bool:
        env = self.env
        env.em.set_state(self.templates[door_group(self.rom_bytes, door_ptr)])
        apply_mock_loadout(env, loadout)
        for area in range(8):
            ram.write_wram_u8(env, ram.ADDR_BOSS_BITS + area, int(boss_bits_map.get(area, 0xFF)))
        for off in range(32):
            ram.write_wram_u8(env, ram.ADDR_DOOR_BITS + off, 0xFF)
        if clear_events:
            for off in range(8):
                ram.write_wram_u8(env, ram.ADDR_EVENT_FLAGS + off, 0)
            ram.write_wram_u8(env, ram.ADDR_TIMER_TYPE, 0)
        # Statues sunk (event 10), Maridia tube broken (11), Metroid halls cleared (16-19).
        for off, bits in ((1, 0x0C), (2, 0x0F)):
            ram.write_wram_u8(env, ram.ADDR_EVENT_FLAGS + off, ram.read_wram_u8(env, ram.ADDR_EVENT_FLAGS + off) | bits)
        ram.write_wram_u16(env, ram.ADDR_DOOR_DEF_PTR, door_ptr)
        idle = np.zeros(12, dtype=np.uint8)
        for frame in range(max_frames):
            env.step(idle)
            if (
                frame > 20
                and ram.read_wram_u16(env, ram.ADDR_GAME_STATE) == ram.GS_ORDINARY
                and ram.read_wram_u16(env, ram.ADDR_DOOR_TRANSITION) == 0
                and ram.read_wram_u16(env, _ADDR_ELEVATOR_STATUS) == 0
            ):
                for _ in range(_ARRIVAL_SETTLE_FRAMES + max(0, int(rng_wait_frames))):
                    env.step(idle)
                return True
        return False

    def session(self) -> runner.MapRandoSession:
        ses = runner.MapRandoSession(self.env)
        ses.frames = []
        return ses


# ---------------------------------------------------------------------------
# Trying edges
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SweepOptions:
    rom: str
    tier: str = "controller"
    bank_path: str = str(DEFAULT_BANK_PATH)
    width: int = 160
    step_seconds: float = 120.0
    kinds: tuple[str, ...] = ("door", "item")
    only: frozenset[tuple[int, int, int, str]] | None = None
    exclude_origin: str | None = None
    origin: str = "gym"
    preset: str = "Basic"
    readonly_bank: bool = False


def _attempt(
    gym: RoomGym, snap: bytes, perc: runner.RoomPerception, to_node: int, kind: str, strats: tuple[str, ...],
    bank: SolutionBank | None, opts: SweepOptions, *, from_node: int | None = None,
) -> tuple[bool, str, str, int, dict[str, Any] | None]:
    """Climb the tiers from ``snap``; returns ``(ok, tier, detail, frames, bank report)``."""
    env, logic = gym.env, gym.logic
    room = logic.by_snes_room_id(perc.room_id)
    assert room is not None
    node = room.nodes[to_node]
    lift = kind == "door" and skills.is_elevator_node(room, to_node)
    target = (perc.item_positions_px if kind == "item" else perc.door_positions_px).get(to_node)
    if target is None:
        target = runner._fallback_target_px(room, to_node)
    if target is None:
        return False, "none", "no_target_position", 0, None
    slot, name = perc.item_plm_slots.get(to_node), perc.visible_items.get(to_node)
    lock = perc.door_locks.get(to_node)
    lift_dir = skills.elevator_direction_for_node(room, to_node) if lift else None
    common: dict[str, Any] = dict(goal_kind=kind, item_plm_slot=slot, item_name=name, lock_color=lock)
    eff_from_node = from_node if from_node is not None else perc.node_id
    nav: dict[str, Any] = dict(
        common, rom_path=str(gym.rom), width=opts.width, jobs=1, is_elevator=lift, elevator_direction=lift_dir,
        door_direction=str(node.door_orientation or "").lower() or None, strat_names=strats,
        water_room=any(n.physics == "water" for n in room.nodes.values()),
        from_node=eff_from_node, to_node=to_node,
    )
    detail, tier, report = "", "controller", None
    for tier in _TIERS[: _TIERS.index(opts.tier) + 1]:
        env.em.set_state(snap)
        ses = gym.session()
        base = runner._capture_step_item_baseline(
            env, ses.state, room_id=perc.room_id, slot=slot, item_arg=perc.item_plm_args.get(to_node), item_name=name,
        ) if kind == "item" else None
        meta: dict[str, Any] = {}
        if tier == "controller":
            ok, _, detail = runner.navigate_in_room(
                ses, target, live_mode=True, allow_hard_solvers=True,
                deadline=time.monotonic() + 15.0, nav_meta=meta, **nav,
            )
        elif tier == "bank":
            assert bank is not None
            got = try_bank(
                ses, bank, target, is_elevator=lift, elevator_direction=lift_dir,
                exclude_origin=opts.exclude_origin, **common,
            )
            report, ok = got.to_meta(), got.ok
            detail = detail if not ok else got.how
        else:
            ok, _, detail = runner.navigate_in_room(
                ses, target, deadline=time.monotonic() + opts.step_seconds, nav_meta=meta, **nav,
            )
        st = ses.sync_state()
        if ok and kind == "door":
            same_room_door = (
                int(st.room_id) == perc.room_id
                and node.door_ptr is not None
                and int(st.door_def_ptr) == node.door_ptr
                and (perc.node_id is None or room.nodes[perc.node_id].door_ptr != node.door_ptr)
            )
            if int(st.room_id) == perc.room_id and not same_room_door:
                ok, detail = False, "door_no_room_change"
            elif node.door_ptr is not None and int(st.door_def_ptr) != node.door_ptr:
                ok, detail = False, "wrong_exit"
        elif ok and not runner._verify_step_item_collected(env, st, base):
            ok, detail = False, "item_not_collected"
        if ok and int(st.health) <= 0:
            ok, detail = False, "died"
        if ok:
            if bank is not None and not opts.readonly_bank and (report is None or report["how"] != "replay"):
                name_tier = str(meta.get("tier") or f"bank:{report['how'] if report else ''}")
                bank.add(capture_solution(
                    env, snap, ses.frames, EdgeKey.of(perc.room_id, kind, target), tier=name_tier, origin=opts.origin,
                ))
            return True, tier, detail, int(ses.frame), report
    return False, tier, detail, 0, report


def run_entry(
    gym: RoomGym, door_ptr: int, loadout_name: str, bank: SolutionBank | None, opts: SweepOptions,
) -> Iterator[GymResult]:
    """Warp in once, then try every reachable exit and item from that same state."""
    env, logic = gym.env, gym.logic
    if not gym.warp(door_ptr, LOADOUTS[loadout_name]):
        return
    snap = env.em.get_state()
    perc = runner.perceive_room(env, logic)
    room = logic.by_snes_room_id(perc.room_id)
    if room is None or perc.node_id is None:
        return
    state = ram.parse_env_state(env)
    inv = InventorySnapshot.from_state(state, flags=perc.defeated_boss_flags)
    reach = logic.reachable_in_room(perc.room_id, perc.node_id, inv, door_locks=perc.door_locks).reachable_nodes
    hp = int(state.health)
    ammo = (int(state.missiles), int(state.super_missiles), int(state.power_bombs))
    for to_node in sorted(reach):
        node = room.nodes.get(to_node)
        if node is None or to_node == perc.node_id:
            continue
        if to_node in perc.visible_items:
            kind = "item"
        elif runner._is_traversable_door(room, to_node, perc):
            kind = "door"
        else:
            continue
        if kind not in opts.kinds:
            continue
        if opts.only is not None and (perc.room_id, perc.node_id, to_node, loadout_name) not in opts.only:
            continue
        strat_names = tuple(reach[to_node].strat_names or ())
        t0 = time.monotonic()
        try:
            ok, tier, detail, frames, report = _attempt(
                gym, snap, perc, to_node, kind, strat_names, bank, opts,
            )
        except Exception as exc:  # one broken skill must not end a sweep
            ok, tier, detail, frames, report = False, "error", f"{type(exc).__name__}: {exc}"[:160], 0, None
        end = ram.parse_env_state(env)
        spent = tuple(max(0, a - b) for a, b in zip(
            ammo, (int(end.missiles), int(end.super_missiles), int(end.power_bombs))))
        yield GymResult(
            door_ptr=door_ptr, loadout=loadout_name, room_id=perc.room_id, room=room.name,
            from_node=perc.node_id, to_node=to_node, kind=kind, ok=ok, tier=tier, detail=detail, frames=frames,
            wall_s=round(time.monotonic() - t0, 3), energy_lost=max(0, hp - int(end.health)) if ok else 0,
            ammo_used=spent if ok else (0, 0, 0), bank=report, strat_names=strat_names,  # type: ignore[arg-type]
        )


# ---------------------------------------------------------------------------
# Sweeping on many cores
# ---------------------------------------------------------------------------


def _worker(tasks: Any, results: Any, opts: SweepOptions) -> None:
    os.environ["RETRO_SM_MAX_JOBS"] = "1"
    os.environ["SUPER_METROID_ROLLOUT_JOBS"] = "1"
    gym = RoomGym(Path(opts.rom), preset=opts.preset)
    bank = SolutionBank(opts.bank_path, readonly=opts.readonly_bank) if opts.tier != "controller" else None
    try:
        while True:
            try:
                task = tasks.get_nowait()
            except queue.Empty:
                break
            for res in run_entry(gym, *task, bank, opts):
                results.put(res)
    finally:
        gym.env.close()
        if bank is not None:
            bank.close()
        results.put(None)


def sweep(
    opts: SweepOptions, out: Path, *, loadouts: Sequence[str], jobs: int, sample: float = 1.0,
    max_seconds: float = 0.0, door_ptrs: Sequence[int] | None = None, log: Callable[[str], None] = print,
) -> list[GymResult]:
    """Run every ``(door, loadout)`` entry; append each result to ``out`` as it lands."""
    gym = RoomGym(Path(opts.rom), preset=opts.preset)  # also builds the templates once, before the workers need them
    try:
        entries = [(p, lo) for p in (door_ptrs or gym.door_ptrs()) for lo in loadouts]
    finally:
        gym.env.close()
    random.Random(7).shuffle(entries)
    entries = entries[: max(1, round(len(entries) * sample))]
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    ctx = mp.get_context("spawn")
    tasks, results = ctx.Queue(), ctx.Queue()
    for entry in entries:
        tasks.put(entry)
    n = max(1, min(jobs, len(entries)))
    procs = [ctx.Process(target=_worker, args=(tasks, results, opts)) for _ in range(n)]
    t0 = time.monotonic()
    for p in procs:
        p.start()
    done: list[GymResult] = []
    out.parent.mkdir(parents=True, exist_ok=True)
    live = n
    with out.open("w", encoding="utf-8") as fh:
        while live:
            if max_seconds and time.monotonic() - t0 > max_seconds:
                log(f"[gym] stopped at the {max_seconds:.0f}s budget; results are partial")
                break
            try:
                res = results.get(timeout=2.0)
            except queue.Empty:
                if not any(p.is_alive() for p in procs):
                    log("[gym] every worker exited early; results are partial")
                    break
                continue
            if res is None:
                live -= 1
                continue
            done.append(res)
            fh.write(json.dumps(asdict(res)) + "\n")
            fh.flush()
            if len(done) % 200 == 0:
                log(f"[gym] {len(done)} attempts, {sum(r.ok for r in done) / len(done):.0%} ok, {time.monotonic() - t0:.0f}s")
    if live:  # stopped early: nobody will drain the task queue, so do not wait for it on exit
        tasks.cancel_join_thread()
        results.cancel_join_thread()
        for p in procs:
            p.terminate()
    for p in procs:
        p.join(timeout=10.0)
    log(f"[gym] {len(entries)} entries, {len(done)} attempts in {time.monotonic() - t0:.0f}s on {n} workers -> {out}")
    return done


# ---------------------------------------------------------------------------
# Real seed runs
# ---------------------------------------------------------------------------


def rom_for_tape(tape: Path) -> Path:
    """Find the seed ROM a tape was recorded on, by hash."""
    with np.load(tape, allow_pickle=False) as npz:
        want = json.loads(npz["metadata"].item())["rom_sha256"]
    roms_root = REPO_DIR / "roms"
    if roms_root.is_dir():
        for root in sorted(roms_root.glob("maprando*")):
            if not root.is_dir() or root.is_symlink():
                continue
            for rom in sorted(root.glob("seed_*/*.sfc")):
                if sha256(rom.read_bytes()).hexdigest() == want:
                    return rom
    raise FileNotFoundError(f"no ROM under roms/maprando* matches {tape}")


def _import_job(job: tuple[str, str]) -> str:
    tape, bank_path = Path(job[0]), job[1]
    got = import_tape(SolutionBank(bank_path), tape, rom_for_tape(tape))
    return f"[gym] {tape.name}: {got['steps']} steps, {got['stored']} stored"


def _transfer_job(job: tuple[str, str, float]) -> list[dict[str, Any]]:
    """Try the bank on one run's slow and failed steps, ignoring that seed's own solutions."""
    tape, bank_path, min_wall = Path(job[0]), job[1], job[2]
    rom = rom_for_tape(tape)
    bank = SolutionBank(bank_path, readonly=True)
    rows: list[dict[str, Any]] = []
    for step in walk_tape(tape, rom):
        rec = step.record
        if rec["success"] and rec["wall_s"] < min_wall:
            continue
        ses = runner.MapRandoSession(step.env)
        ses.frames = []
        node, perc = rec["to_node"], step.perc
        got = try_bank(
            ses, bank, step.target_px, goal_kind=step.kind, item_plm_slot=perc.item_plm_slots.get(node),
            item_name=perc.visible_items.get(node), lock_color=perc.door_locks.get(node), exclude_origin=rom.stem,
        )
        rows.append({
            "tape": tape.stem, "room": perc.room_name, "room_id": perc.room_id, "from_node": rec["from_node"],
            "to_node": node, "kind": step.kind, "was_ok": rec["success"], "was_wall_s": rec["wall_s"],
            "energy": rec["energy_before"], **got.to_meta(),
        })
    return rows


def format_transfer(rows: Sequence[dict[str, Any]]) -> str:
    lines = ["original   steps  with donor  cleared    orig wall s  bank core-s"]
    for was_ok, label in ((True, "slow ok"), (False, "failed")):
        mine = [r for r in rows if r["was_ok"] is was_ok]
        hits = [r for r in mine if r["ok"]]
        lines.append(
            f"{label:9} {len(mine):6} {sum(r['donors'] > 0 for r in mine):11} {len(hits):8} "
            f"{sum(r['was_wall_s'] for r in hits):7.0f}/{sum(r['was_wall_s'] for r in mine):<7.0f} "
            f"{sum(r['wall_s'] for r in mine):8.0f}"
        )
    edges = {(r["room_id"], r["from_node"], r["to_node"]) for r in rows}
    won = {(r["room_id"], r["from_node"], r["to_node"]) for r in rows if r["ok"]}
    lines.append(f"distinct edges: {len(won)} of {len(edges)} cleared at least once")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Failure cases from real runs
# ---------------------------------------------------------------------------


def _case_job(job: tuple[SweepOptions, list[FailureCase]]) -> list[dict[str, Any]]:
    """Retry failures of one seed from their real entry states. One ROM per process."""
    os.environ["RETRO_SM_MAX_JOBS"] = "1"
    os.environ["SUPER_METROID_ROLLOUT_JOBS"] = "1"
    opts, cases = job
    gym = RoomGym(Path(opts.rom), warps=False, preset=opts.preset)
    bank = SolutionBank(opts.bank_path, readonly=opts.readonly_bank) if opts.tier != "controller" else None
    rows = []
    try:
        for case in cases:
            m = case.meta
            gym.env.em.set_state(case.state)
            perc = runner.perceive_room(gym.env, gym.logic)
            t0 = time.monotonic()
            try:
                ok, tier, detail, frames, _ = _attempt(
                    gym, case.state, perc, int(m["to_node"]), m["kind"], tuple(m["strat_names"]), bank, opts,
                    from_node=int(m["from_node"]) if m.get("from_node") is not None else perc.node_id,
                )
            except Exception as exc:  # one broken skill must not end the pass
                ok, tier, detail, frames = False, "error", f"{type(exc).__name__}: {exc}"[:160], 0
            rows.append({
                "case": str(case.path), "seed": Path(m["rom"]).stem, "room": m["room"], "room_id": m["room_id"],
                "from_node": m["from_node"], "to_node": m["to_node"], "kind": m["kind"], "was": m["detail"],
                "ok": ok, "tier": tier, "detail": detail, "frames": frames, "wall_s": round(time.monotonic() - t0, 2),
            })
    finally:
        gym.env.close()
        if bank is not None:
            bank.close()
    return rows


def _case_worker(job: tuple[SweepOptions, list[FailureCase]], results: Any) -> None:
    try:
        results.put((True, _case_job(job)))
    except BaseException as exc:
        results.put((False, f"{type(exc).__name__}: {exc}"))


def run_cases(
    cases: Sequence[FailureCase],
    *,
    tier: str,
    bank_path: Path,
    step_seconds: float,
    jobs: int,
    include_holdout: bool = False,
    preset: str = "Basic",
    readonly_bank: bool = False,
) -> Iterator[dict[str, Any]]:
    canonical_preset = normalize_preset_name(preset)
    by_rom: dict[str, list[FailureCase]] = {}
    for case in cases:
        # A holdout seed is a measurement. Practising on its rooms would spend it unless explicitly opted in.
        if include_holdout or not case.meta.get("holdout"):
            by_rom.setdefault(case.meta["rom"], []).append(case)
    work: list[tuple[SweepOptions, list[FailureCase]]] = []
    for path, mine in sorted(by_rom.items()):
        opts = SweepOptions(
            rom=path,
            tier=tier,
            bank_path=str(bank_path),
            step_seconds=step_seconds,
            origin=Path(path).stem,
            preset=canonical_preset,
            readonly_bank=readonly_bank,
        )
        work += [(opts, mine[i:i + 4]) for i in range(0, len(mine), 4)]
    if not work:
        return
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    # Non-daemonic per-batch processes: one ROM per process for fastcore, while still
    # allowing tier=search workers to spawn beam_search's nested rollout pool.
    ctx = mp.get_context("spawn")
    results = ctx.Queue()
    max_live = max(1, min(max(1, int(jobs)), len(work)))
    pending = iter(work)
    active: list[Any] = []

    def _launch_next() -> bool:
        try:
            job = next(pending)
        except StopIteration:
            return False
        proc = ctx.Process(target=_case_worker, args=(job, results), daemon=False)
        proc.start()
        active.append(proc)
        return True

    try:
        for _ in range(max_live):
            if not _launch_next():
                break
        remaining = len(work)
        while remaining > 0:
            try:
                ok_batch, payload = results.get(timeout=1.0)
            except queue.Empty:
                if not any(p.is_alive() for p in active):
                    raise RuntimeError(f"gym cases worker exited early with {remaining} batch(es) left")
                continue
            remaining -= 1
            for p in list(active):
                if not p.is_alive():
                    p.join(timeout=1.0)
                    active.remove(p)
            _launch_next()
            if not ok_batch:
                raise RuntimeError(f"gym cases worker failed: {payload}")
            yield from payload
    finally:
        aborted = any(p.is_alive() for p in active)
        for p in active:
            if p.is_alive():
                p.terminate()
            p.join(timeout=5.0)
        if aborted:
            results.cancel_join_thread()
        results.close()
        if not aborted:
            results.join_thread()


# ---------------------------------------------------------------------------
# Boss gym
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BossResult:
    """One boss fight attempt from a warped boss-room entry."""

    boss_id: str
    room_id: int
    room: str
    entry_node: int
    door_ptr: int
    loadout: str
    mode: str
    rng_offset: int
    strategy: str
    ready: bool
    ok: bool
    detail: str
    frames: int
    wall_s: float
    energy_before: int
    energy_after: int
    energy_lost: int
    ammo_used: tuple[int, int, int] = (0, 0, 0)

    @property
    def key(self) -> tuple[str, int, str, str, int]:
        return self.boss_id, self.entry_node, self.loadout, self.mode, self.rng_offset


@dataclass(frozen=True)
class BossSweepOptions:
    rom: str
    max_frames: int = 7200
    preset: str = "Basic"


def boss_alive_bitmasks(room_id: int) -> dict[int, int]:
    """Return ``{area_idx: byte_value}`` keeping all other bosses beaten and ``room_id``'s boss alive."""
    rid = int(room_id)
    meta = combat_adapter.BOSS_ROOM_MAP.get(rid)
    if meta is None:
        raise KeyError(f"Unknown boss room_id: 0x{rid:04X}")
    masks = {area: 0xFF for area in range(8)}
    clear_mask = meta.boss_bit_mask
    if rid == combat_adapter.ROOM_MOTHER_BRAIN:
        # Tourian boss bit 0 (0x01) causes Mother Brain Room setup to trigger EVENT_MOTHER_BRAIN_DEFEATED.
        clear_mask |= 0x01
    masks[meta.boss_area_idx] = 0xFF & ~clear_mask
    return masks


def resolve_boss_selection(spec: str) -> tuple[str, ...]:
    """Expand a boss group name or comma-separated boss ID list."""
    out: list[str] = []
    for raw in spec.split(","):
        token = raw.strip().lower()
        if not token:
            continue
        if token in BOSS_GROUPS:
            for bid in BOSS_GROUPS[token]:
                if bid not in out:
                    out.append(bid)
        elif token in BOSS_ID_TO_ROOM:
            if token not in out:
                out.append(token)
        else:
            valid = ", ".join((*BOSS_GROUPS, *ALL_BOSSES))
            raise ValueError(f"unknown boss {raw!r}; expected one of: {valid}")
    if not out:
        raise ValueError("empty boss selection")
    return tuple(out)


def boss_door_ptrs(
    rom_bytes: bytes,
    logic: RoomLogicIndex,
    templates: Mapping[tuple[int, bool], bytes],
    boss_ids: Sequence[str],
    *,
    all_doors: bool = False,
) -> list[tuple[str, int, int, int]]:
    """Return ``[(boss_id, room_id, entry_node, door_ptr), ...]`` reachable in ``rom_bytes``."""
    all_ptrs = sorted({
        n.door_ptr
        for room in logic.rooms.values()
        for n in room.nodes.values()
        if n.door_ptr is not None and door_group(rom_bytes, n.door_ptr) in templates
    })
    by_dst: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for ptr in all_ptrs:
        base = 0x10000 + (ptr & 0xFFFF)
        dst_room = int.from_bytes(rom_bytes[base : base + 2], "little")
        direction, is_lift = door_group(rom_bytes, ptr)
        if not is_lift and dst_room in combat_adapter.BOSS_ROOM_MAP:
            by_dst[dst_room].append((ptr, _DIR_TO_ENTRY_ORIENT[direction]))

    entries: list[tuple[str, int, int, int]] = []
    for boss_id in boss_ids:
        rid = BOSS_ID_TO_ROOM[boss_id]
        room = logic.by_snes_room_id(rid)
        if room is None:
            continue
        node_order = BOSS_ENTRY_NODES.get(boss_id, ())
        want_nodes = node_order if all_doors else node_order[:1]
        for nid in want_nodes:
            node = room.nodes.get(nid)
            if node is None:
                continue
            want_orient = str(node.door_orientation or "").lower()
            match = next((ptr for ptr, orient in by_dst.get(rid, ()) if orient == want_orient), None)
            if match is not None:
                entries.append((boss_id, rid, nid, match))
    return entries


def run_boss_attempt(
    gym: RoomGym,
    boss_id: str,
    room_id: int,
    entry_node: int,
    door_ptr: int,
    loadout_name: str,
    *,
    live_mode: bool = False,
    rng_offset: int = 0,
    max_frames: int = 7200,
) -> BossResult:
    """Warp into one boss room with the boss alive, fight it, and score the outcome."""
    mode = "live" if live_mode else "offline"
    room = gym.logic.by_snes_room_id(room_id)
    room_name = room.name if room is not None else f"0x{room_id:04X}"
    t0 = time.monotonic()
    if not gym.warp_boss(door_ptr, room_id, BOSS_LOADOUTS[loadout_name], rng_wait_frames=rng_offset):
        return BossResult(
            boss_id=boss_id, room_id=room_id, room=room_name, entry_node=entry_node, door_ptr=door_ptr,
            loadout=loadout_name, mode=mode, rng_offset=rng_offset, strategy="warp_failed", ready=False,
            ok=False, detail="warp_failed", frames=0, wall_s=round(time.monotonic() - t0, 3),
            energy_before=0, energy_after=0, energy_lost=0,
        )

    env = gym.env
    st0 = ram.parse_env_state(env)
    try:
        readiness = combat_adapter.boss_readiness(room_id, st0, preset=gym.preset, entry_node=entry_node)  # type: ignore[call-arg]
    except TypeError:
        readiness = combat_adapter.boss_readiness(room_id, st0)
    hp0 = int(st0.health) + int(st0.reserve_health)
    ammo0 = (int(st0.missiles), int(st0.super_missiles), int(st0.power_bombs))
    ses = gym.session()
    ok = False
    detail = "ok"

    orig_set_state = getattr(env.em, "set_state", None)
    if live_mode and orig_set_state is not None:
        def _forbid_set_state(*_a: Any, **_k: Any) -> Any:
            raise RuntimeError("live_restore_violation: set_state called during live boss fight")
        env.em.set_state = _forbid_set_state

    try:
        if live_mode:
            try:
                combat_adapter.play_boss_live(ses, room_id, rom_path=str(gym.rom), max_frames=max_frames, preset=gym.preset)
            except TypeError:
                combat_adapter.play_boss_live(ses, room_id, rom_path=str(gym.rom), max_frames=max_frames)
        else:
            try:
                combat_adapter.play_boss_adaptive(ses, room_id, rom_path=str(gym.rom), max_frames=max_frames, preset=gym.preset)
            except TypeError:
                combat_adapter.play_boss_adaptive(ses, room_id, rom_path=str(gym.rom), max_frames=max_frames)
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"[:160]
    finally:
        if live_mode and orig_set_state is not None:
            env.em.set_state = orig_set_state

    st1 = ses.sync_state()
    hp1 = int(st1.health) + int(st1.reserve_health)
    defeated = combat_adapter.is_boss_defeated(env, room_id)
    dead = combat_adapter._is_samus_dead(st1)
    if defeated and not dead:
        ok = True
        detail = "ok"
    elif detail == "ok":
        detail = "died" if dead else "boss_not_defeated"

    ammo1 = (int(st1.missiles), int(st1.super_missiles), int(st1.power_bombs))
    spent = tuple(max(0, a - b) for a, b in zip(ammo0, ammo1))
    return BossResult(
        boss_id=boss_id,
        room_id=room_id,
        room=room_name,
        entry_node=entry_node,
        door_ptr=door_ptr,
        loadout=loadout_name,
        mode=mode,
        rng_offset=rng_offset,
        strategy=readiness.strategy,
        ready=readiness.ready,
        ok=ok,
        detail=detail,
        frames=int(ses.frame),
        wall_s=round(time.monotonic() - t0, 3),
        energy_before=hp0,
        energy_after=hp1,
        energy_lost=max(0, hp0 - hp1),
        ammo_used=spent,  # type: ignore[arg-type]
    )


def _boss_worker(tasks: Any, results: Any, opts: BossSweepOptions) -> None:
    os.environ["RETRO_SM_MAX_JOBS"] = "1"
    os.environ["SUPER_METROID_ROLLOUT_JOBS"] = "1"
    gym = RoomGym(Path(opts.rom), preset=opts.preset)
    try:
        while True:
            try:
                task = tasks.get_nowait()
            except queue.Empty:
                break
            boss_id, room_id, entry_node, door_ptr, loadout_name, live_mode, rng_offset = task
            results.put(
                run_boss_attempt(
                    gym,
                    boss_id,
                    room_id,
                    entry_node,
                    door_ptr,
                    loadout_name,
                    live_mode=live_mode,
                    rng_offset=rng_offset,
                    max_frames=opts.max_frames,
                )
            )
    finally:
        gym.env.close()
        results.put(None)


def sweep_bosses(
    opts: BossSweepOptions,
    out: Path,
    *,
    boss_ids: Sequence[str],
    loadouts: Sequence[str],
    modes: Sequence[str] = ("offline",),
    rng_offsets: Sequence[int] = (0, 17, 43),
    all_doors: bool = False,
    jobs: int = 4,
    log: Callable[[str], None] = print,
) -> list[BossResult]:
    """Run boss gym across ``(boss, door, loadout, mode, rng_offset)`` and stream JSONL to ``out``."""
    gym = RoomGym(Path(opts.rom), preset=opts.preset)
    door_entries = boss_door_ptrs(gym.rom_bytes, gym.logic, gym.templates, boss_ids, all_doors=all_doors)
    gym.env.close()
    work = [
        (boss_id, rid, nid, ptr, lo, mode == "live", int(rng))
        for boss_id, rid, nid, ptr in door_entries
        for lo in loadouts
        for mode in modes
        for rng in rng_offsets
    ]
    if not work:
        return []
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    ctx = mp.get_context("spawn")
    tasks, results = ctx.Queue(), ctx.Queue()
    for item in work:
        tasks.put(item)
    n = max(1, min(jobs, 4, len(work)))
    procs = [ctx.Process(target=_boss_worker, args=(tasks, results, opts)) for _ in range(n)]
    t0 = time.monotonic()
    for p in procs:
        p.start()
    done: list[BossResult] = []
    out.parent.mkdir(parents=True, exist_ok=True)
    live = n
    with out.open("w", encoding="utf-8") as fh:
        while live:
            try:
                res = results.get(timeout=2.0)
            except queue.Empty:
                if not any(p.is_alive() for p in procs):
                    log("[boss-gym] every worker exited early; results are partial")
                    break
                continue
            if res is None:
                live -= 1
                continue
            done.append(res)
            fh.write(json.dumps(asdict(res)) + "\n")
            fh.flush()
            status = "WIN " if res.ok else "FAIL"
            log(
                f"[boss-gym] {len(done):3d}/{len(work)} {status} {res.boss_id:13s} n{res.entry_node} "
                f"[{res.loadout:7s}/{res.mode:7s} rng={res.rng_offset:2d}] "
                f"{res.frames:5d}f dE={res.energy_lost:3d} {res.wall_s:5.1f}s {res.detail}"
            )
    for p in procs:
        p.join(timeout=10.0)
    wins = sum(r.ok for r in done)
    log(
        f"[boss-gym] {wins}/{len(done)} ({wins / max(1, len(done)):.0%}) wins "
        f"in {time.monotonic() - t0:.1f}s on {n} workers -> {out}"
    )
    return done


def load_boss_results(path: Path) -> list[BossResult]:
    rows = (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    return [BossResult(**{**r, "ammo_used": tuple(r["ammo_used"])}) for r in rows]


def format_boss_report(
    results: Sequence[BossResult],
    baseline: Sequence[BossResult] | None = None,
) -> str:
    """Format per-boss, per-loadout, per-mode win rates, average frames, energy lost, and failures."""
    lines: list[str] = []
    groups: dict[tuple[str, str, str], list[BossResult]] = defaultdict(list)
    for r in results:
        groups[r.boss_id, r.loadout, r.mode].append(r)

    boss_order = {bid: i for i, bid in enumerate(ALL_BOSSES)}
    lo_order = {name: i for i, name in enumerate(BOSS_LOADOUTS)}
    ordered_keys = sorted(
        groups.keys(),
        key=lambda k: (boss_order.get(k[0], 99), lo_order.get(k[1], 99), k[2]),
    )
    lines.append("boss           loadout  mode      wins      win%   avg_f  avg_dE  wall_s  failures")
    for key in ordered_keys:
        boss_id, loadout, mode = key
        rows = groups[key]
        wins = [r for r in rows if r.ok]
        fails = [r for r in rows if not r.ok]
        avg_f = sum(r.frames for r in wins) / len(wins) if wins else 0.0
        avg_de = sum(r.energy_lost for r in wins) / len(wins) if wins else 0.0
        wall = sum(r.wall_s for r in rows)
        fail_str = ", ".join(
            f"{d[:36]} x{c}" for d, c in Counter(r.detail for r in fails).most_common(2)
        )
        lines.append(
            f"{boss_id:14} {loadout:8} {mode:7} {len(wins):3d}/{len(rows):<3d} "
            f"({len(wins) / len(rows):4.0%}) {avg_f:7.0f} {avg_de:7.1f} {wall:7.1f}  {fail_str}"
        )
    total_wins = sum(r.ok for r in results)
    if results:
        lines.append(
            f"\nTotal: {total_wins}/{len(results)} ({total_wins / len(results):.0%}) wins, "
            f"{sum(r.wall_s for r in results):.1f}s core-time"
        )
    if baseline is not None:
        old, new = ({r.key: r for r in rs} for rs in (baseline, results))
        shared = old.keys() & new.keys()
        fixed = sorted(k for k in shared if new[k].ok and not old[k].ok)
        broken = sorted(k for k in shared if old[k].ok and not new[k].ok)
        lines.append(f"Against baseline: {len(shared)} shared, {len(fixed)} fixed, {len(broken)} broken")
        for k in fixed[:12]:
            r = new[k]
            lines.append(f"  fixed   {r.boss_id} n{r.entry_node} [{r.loadout}/{r.mode} rng={r.rng_offset}] {r.frames}f dE={r.energy_lost}")
        for k in broken[:12]:
            r = new[k]
            lines.append(f"  broken  {r.boss_id} n{r.entry_node} [{r.loadout}/{r.mode} rng={r.rng_offset}] {r.detail}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


def load_results(path: Path) -> list[GymResult]:
    rows = (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    return [
        GymResult(
            **{
                **r,
                "ammo_used": tuple(r["ammo_used"]),
                "strat_names": tuple(r.get("strat_names") or ()),
            }
        )
        for r in rows
    ]


def format_report(results: Sequence[GymResult], baseline: Sequence[GymResult] | None = None, *, top: int = 12) -> str:
    lines: list[str] = []
    groups: dict[tuple[str, str], list[GymResult]] = defaultdict(list)
    for r in results:
        groups[r.loadout, r.kind].append(r)
    lines.append("loadout  kind   tried  cleared          controller  bank  search   core-s")
    for (loadout, kind), rows in sorted(groups.items()):
        ok = [r for r in rows if r.ok]
        by = Counter(r.tier for r in ok)
        lines.append(
            f"{loadout:8} {kind:5} {len(rows):6} {len(ok):6} ({len(ok) / len(rows):4.0%}) "
            f"{by['controller']:12} {by['bank']:5} {by['search']:7} {sum(r.wall_s for r in rows):8.0f}"
        )
    fails: dict[str, list[GymResult]] = defaultdict(list)
    for r in results:
        if not r.ok:
            fails[r.room].append(r)
    if fails:
        lines.append(f"\nRooms with most failures ({len(fails)} rooms fail something):")
        for name, rows in sorted(fails.items(), key=lambda t: -len(t[1]))[:top]:
            why = Counter(r.detail.split(":")[-1][:24] for r in rows).most_common(2)
            lines.append(f"  {len(rows):3}  {name:38} " + ", ".join(f"{d} x{c}" for d, c in why))
    if baseline is not None:
        old, new = ({r.key: r for r in rs} for rs in (baseline, results))
        shared = old.keys() & new.keys()
        fixed = sorted(k for k in shared if new[k].ok and not old[k].ok)
        broken = sorted(k for k in shared if old[k].ok and not new[k].ok)
        lines.append(f"\nAgainst baseline: {len(shared)} shared, {len(fixed)} fixed, {len(broken)} broken")
        for k in broken[: 2 * top]:
            r = new[k]
            lines.append(f"  broken  {r.room} n{r.from_node}->n{r.to_node} [{r.loadout}] {r.detail}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m super_metroid.maprando.gym", description="Map Rando room gym.")
    parser.add_argument("--bank", type=Path, default=DEFAULT_BANK_PATH)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sw = sub.add_parser("sweep", help="Try every reachable exit and item from every door.")
    sw.add_argument("--rom", type=Path, default=DEFAULT_ROM)
    sw.add_argument("--preset", default="Basic", help="Skill-assumption preset: Basic .. Insane+ (default: Basic).")
    sw.add_argument("--tier", choices=_TIERS, default="bank", help="Highest tier to try.")
    sw.add_argument("--loadouts", default="early,space", help=f"Comma list of {', '.join(LOADOUTS)}.")
    sw.add_argument("--kinds", default="door,item")
    sw.add_argument("--jobs", type=int, default=16)
    sw.add_argument("--sample", type=float, default=1.0, help="Fraction of entries (fixed shuffle).")
    sw.add_argument("--max-seconds", type=float, default=0.0)
    sw.add_argument("--step-seconds", type=float, default=120.0, help="Search cap per edge, on one core.")
    sw.add_argument("--width", type=int, default=160)
    sw.add_argument("--failed-in", type=Path, help="Only retry edges that failed in this result file.")
    sw.add_argument("--exclude-origin", help="Ignore bank rows from this ROM stem (for transfer tests).")
    sw.add_argument("--readonly-bank", action="store_true", help="Open the solution bank read-only and never insert new rows.")
    sw.add_argument("--out", type=Path, default=GYM_DIR / "latest.jsonl")
    rp = sub.add_parser("report", help="Summarise a result file, optionally against another.")
    rp.add_argument("results", type=Path)
    rp.add_argument("--baseline", type=Path)
    bs = sub.add_parser("bosses", help="Run the Boss Gym across bosses, loadouts, RNG offsets, and offline/live modes.")
    bs.add_argument("--rom", type=Path, default=DEFAULT_ROM)
    bs.add_argument("--preset", default="Basic", help="Skill-assumption preset: Basic .. Insane+ (default: Basic).")
    bs.add_argument("--bosses", default="endgame", help="Group (objectives|endgame|mini|all) or comma list of boss IDs.")
    bs.add_argument("--loadouts", default="weak,normal,strong", help=f"Comma list of {', '.join(BOSS_LOADOUTS)}.")
    bs.add_argument("--rng-offsets", default="0,17,43", help="Comma list of idle-wait RNG offsets on entry.")
    bs.add_argument("--live", action="store_true", help="Use live_mode=True (play_boss_live, zero restores).")
    bs.add_argument("--both-modes", action="store_true", help="Run both offline and live modes.")
    bs.add_argument("--all-doors", action="store_true", help="Test alternate boss entry doors in addition to primary.")
    bs.add_argument("--max-frames", type=int, default=7200)
    bs.add_argument("--jobs", type=int, default=4, help="Worker processes (capped at 4).")
    bs.add_argument("--out", type=Path, default=GYM_DIR / "bosses.jsonl")
    bs.add_argument("--baseline", type=Path, help="Optional baseline boss JSONL to diff against.")
    imp = sub.add_parser("import", help="Bank every cleared step of route tapes.")
    tr = sub.add_parser("transfer", help="Try the bank on the slow and failed steps of route tapes.")
    tr.add_argument("--min-wall", type=float, default=10.0, help="A cleared step is slow from this many seconds.")
    tr.add_argument("--out", type=Path, default=GYM_DIR / "transfer.jsonl")
    for cmd in (imp, tr):
        cmd.add_argument("tapes", nargs="+", type=Path)
        cmd.add_argument("--jobs", type=int, default=14)
    cs = sub.add_parser("cases", help="Retry the failures real runs saved, from their real entry states.")
    cs.add_argument("paths", nargs="+", type=Path, help="Run directories, or single case files.")
    cs.add_argument("--preset", default="Basic", help="Skill-assumption preset: Basic .. Insane+ (default: Basic).")
    cs.add_argument("--tier", choices=_TIERS, default="bank", help="Highest tier to try.")
    cs.add_argument("--jobs", type=int, default=14)
    cs.add_argument("--step-seconds", type=float, default=120.0, help="Search cap per case, on one core.")
    cs.add_argument("--readonly-bank", action="store_true", help="Open the solution bank read-only and never insert new rows.")
    cs.add_argument(
        "--include-holdout",
        action="store_true",
        help="Also replay cases marked holdout=true (only use on graduated/retired holdout seeds).",
    )
    cs.add_argument("--out", type=Path, default=GYM_DIR / "cases.jsonl")
    sub.add_parser("stats", help="Print bank size and hit counts.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    def say(line: str) -> None:
        print(line, flush=True)

    if args.cmd == "report":
        first_line = next((ln for ln in args.results.read_text(encoding="utf-8").splitlines() if ln.strip()), "")
        if first_line and "boss_id" in json.loads(first_line):
            say(format_boss_report(load_boss_results(args.results), load_boss_results(args.baseline) if args.baseline else None))
        else:
            say(format_report(load_results(args.results), load_results(args.baseline) if args.baseline else None))
        return 0
    if args.cmd == "bosses":
        try:
            boss_ids = resolve_boss_selection(args.bosses)
            canonical_preset = normalize_preset_name(args.preset)
        except ValueError as exc:
            parser.error(str(exc))
        lo_names = tuple(s.strip() for s in args.loadouts.split(",") if s.strip())
        unknown_lo = [s for s in lo_names if s not in BOSS_LOADOUTS]
        if unknown_lo:
            parser.error(f"unknown boss loadouts: {', '.join(unknown_lo)}")
        rng_offsets = tuple(int(s.strip()) for s in args.rng_offsets.split(",") if s.strip())
        if not rng_offsets or any(r < 0 for r in rng_offsets):
            parser.error("--rng-offsets must be non-negative integers")
        modes: tuple[str, ...] = ("offline", "live") if args.both_modes else (("live",) if args.live else ("offline",))
        boss_opts = BossSweepOptions(rom=str(args.rom.resolve()), max_frames=args.max_frames, preset=canonical_preset)
        boss_results = sweep_bosses(
            boss_opts,
            args.out,
            boss_ids=boss_ids,
            loadouts=lo_names,
            modes=modes,
            rng_offsets=rng_offsets,
            all_doors=args.all_doors,
            jobs=args.jobs,
            log=say,
        )
        baseline_rows = load_boss_results(args.baseline) if args.baseline else None
        say(format_boss_report(boss_results, baseline_rows))
        return 0
    if args.cmd == "stats":
        say(json.dumps(SolutionBank(args.bank).stats(), indent=2))
        return 0
    if args.cmd == "cases":
        try:
            canonical_preset = normalize_preset_name(args.preset)
        except ValueError as exc:
            parser.error(str(exc))
        case_rows = []
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8") as fh:
            for r in run_cases(
                load_cases(args.paths),
                tier=args.tier,
                bank_path=args.bank,
                step_seconds=args.step_seconds,
                jobs=args.jobs,
                include_holdout=args.include_holdout,
                preset=canonical_preset,
                readonly_bank=args.readonly_bank,
            ):
                case_rows.append(r)
                fh.write(json.dumps(r) + "\n")
                fh.flush()
                say(f"  {'ok  ' if r['ok'] else 'FAIL'} {r['seed'][-7:]} {r['room']} n{r['from_node']}->n{r['to_node']} "
                    f"{r['tier']} {r['detail']} {r['wall_s']:.1f}s (was {r['was']})")
        won = Counter(r["tier"] for r in case_rows if r["ok"])
        say(f"[gym] {sum(won.values())} of {len(case_rows)} real failures now clear: {dict(won)}")
        return 0
    if args.cmd in ("import", "transfer"):
        os.environ.setdefault("OMP_NUM_THREADS", "1")
        with mp.get_context("spawn").Pool(min(args.jobs, len(args.tapes)), maxtasksperchild=1) as pool:
            if args.cmd == "import":
                for line in pool.imap_unordered(_import_job, [(str(t), str(args.bank)) for t in args.tapes]):
                    say(line)
                return 0
            jobs = [(str(t), str(args.bank), args.min_wall) for t in args.tapes]
            rows = [r for part in pool.imap_unordered(_transfer_job, jobs) for r in part]
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        say(format_transfer(rows))
        return 0
    try:
        canonical_preset = normalize_preset_name(args.preset)
    except ValueError as exc:
        parser.error(str(exc))
    names = tuple(s for s in args.loadouts.split(",") if s)
    unknown = [s for s in names if s not in LOADOUTS]
    if unknown:
        parser.error(f"unknown loadouts: {', '.join(unknown)}")
    only, ptrs = None, None
    if args.failed_in is not None:
        failed = [r for r in load_results(args.failed_in) if not r.ok and r.loadout in names]
        only, ptrs = frozenset(r.key for r in failed), sorted({r.door_ptr for r in failed})
    opts = SweepOptions(
        rom=str(args.rom.resolve()), tier=args.tier, bank_path=str(args.bank), width=args.width,
        step_seconds=args.step_seconds, kinds=tuple(args.kinds.split(",")), only=only, exclude_origin=args.exclude_origin,
        preset=canonical_preset, readonly_bank=args.readonly_bank,
    )
    results = sweep(
        opts, args.out, loadouts=names, jobs=args.jobs, sample=args.sample, max_seconds=args.max_seconds,
        door_ptrs=ptrs, log=say,
    )
    say(format_report(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
