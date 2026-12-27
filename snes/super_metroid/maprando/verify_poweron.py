"""Audit a banked seed tape without exposing emulator mutation APIs to replay."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
from typing import Any

from super_metroid import ram
from super_metroid.dev.common import make_maprando_env
from super_metroid.maprando.combat_adapter import (
    BOSS_ROOM_MAP,
    FLAG_MOTHER_BRAIN,
    ROOM_LANDING_SITE,
    ROOM_MOTHER_BRAIN,
    SHIP_BOARDING_POSES,
)
from super_metroid.maprando.ledger import is_single_shot
from super_metroid.maprando.runner import RoomLogicIndex, perceive_room
from super_metroid.maprando.tape import RouteTape, opposing_dpad_frames
from super_metroid.maprando.world import DEFAULT_OBJECTIVES

_FLAG_TO_BOSS_META = {meta.flag_name: meta for meta in BOSS_ROOM_MAP.values()}
_MB_EVENT_BYTE, _MB_EVENT_BIT = divmod(ram.EVENT_MOTHER_BRAIN_DEFEATED, 8)
_MB_BOSS_META = BOSS_ROOM_MAP[ROOM_MOTHER_BRAIN]


class InputOnly:
    def __init__(self, env: Any) -> None:
        self.reset = env.reset
        self.step = env.step
        self.get_ram = env.get_ram


class _MilestoneTracker:
    """Observe objective/MB/escape/ship/credits transitions solely from read-only WRAM."""

    def __init__(self, objective_flags: list[str] | tuple[str, ...]) -> None:
        self.objective_flags = tuple(objective_flags)
        self.gameplay_started: bool = False
        self.objective_frames: dict[str, dict[str, Any]] = {}
        self.all_objectives_frame: int | None = None
        self.mother_brain_defeated_frame: int | None = None
        self.escape_start: dict[str, Any] | None = None
        self.escape_exited_mb: dict[str, Any] | None = None
        self.ship_boarded_info: dict[str, Any] | None = None
        self.credits_frame: int | None = None

    def observe_wram(self, frame: int, wram: Any, *, env: Any | None = None) -> None:
        if len(wram) <= ram.ADDR_BOSS_BITS + 6:
            return
        room_id = int(wram[ram.ADDR_ROOM_ID]) | (int(wram[ram.ADDR_ROOM_ID + 1]) << 8)
        pose = int(wram[ram.ADDR_SAMUS_POSE]) | (int(wram[ram.ADDR_SAMUS_POSE + 1]) << 8)
        game_state = int(wram[ram.ADDR_GAME_STATE]) | (int(wram[ram.ADDR_GAME_STATE + 1]) << 8)
        timer_type = int(wram[ram.ADDR_TIMER_TYPE])

        # Ignore uninitialized pre-boot WRAM (e.g., frame 1 before SNES boot clears RAM).
        if not self.gameplay_started:
            if game_state == 8 and room_id != 0:
                self.gameplay_started = True
            else:
                return

        # 1. Objective flags (from boss bits in $7E:D828..D82F)
        for flag in self.objective_flags:
            if flag in self.objective_frames:
                continue
            meta = _FLAG_TO_BOSS_META.get(flag)
            if meta is None:
                continue
            if int(wram[ram.ADDR_BOSS_BITS + meta.boss_area_idx]) & meta.boss_bit_mask:
                self.objective_frames[flag] = {"frame": int(frame), "room_id": f"0x{room_id:04X}"}
        if (
            self.all_objectives_frame is None
            and self.objective_flags
            and all(f in self.objective_frames for f in self.objective_flags)
        ):
            self.all_objectives_frame = int(frame)

        # 2. Mother Brain defeated (event flag $0E or boss bit 5:0x02 or escape timer in MB room)
        if self.mother_brain_defeated_frame is None:
            mb_ev = bool(int(wram[ram.ADDR_EVENT_FLAGS + _MB_EVENT_BYTE]) & (1 << _MB_EVENT_BIT))
            mb_bit = bool(int(wram[ram.ADDR_BOSS_BITS + _MB_BOSS_META.boss_area_idx]) & _MB_BOSS_META.boss_bit_mask)
            if mb_ev or mb_bit or (timer_type != 0 and room_id == ROOM_MOTHER_BRAIN):
                self.mother_brain_defeated_frame = int(frame)

        # 3. Escape timer started
        if self.escape_start is None and timer_type != 0:
            self.escape_start = {
                "frame": int(frame),
                "timer_type": timer_type,
                "minutes": int(wram[ram.ADDR_ESCAPE_TIMER_MINUTES]),
                "seconds": int(wram[ram.ADDR_ESCAPE_TIMER_SECONDS]),
                "frames": int(wram[ram.ADDR_ESCAPE_TIMER_FRAMES]),
                "room_id": f"0x{room_id:04X}",
            }

        # 4. Exited Mother Brain Room with escape timer active
        if (
            self.escape_start is not None
            and self.escape_exited_mb is None
            and room_id != ROOM_MOTHER_BRAIN
            and game_state == 8
        ):
            self.escape_exited_mb = {"frame": int(frame), "room_id": f"0x{room_id:04X}"}

        # 5. Ship boarding in Landing Site (0x91F8) during escape
        if (
            self.escape_start is not None
            and self.ship_boarded_info is None
            and room_id == ROOM_LANDING_SITE
            and pose in SHIP_BOARDING_POSES
        ):
            self.ship_boarded_info = {
                "frame": int(frame),
                "room_id": f"0x{room_id:04X}",
                "pose": f"0x{pose:04X}",
                "escape_minutes_left": int(wram[ram.ADDR_ESCAPE_TIMER_MINUTES]),
                "escape_seconds_left": int(wram[ram.ADDR_ESCAPE_TIMER_SECONDS]),
            }

        # 6. Credits complete (only probe full predicate once game reaches ending state 39)
        if self.credits_frame is None and game_state == 39:
            check_target = env if env is not None else type("_W", (), {"wram": wram})()
            if ram.credits_complete(check_target):
                self.credits_frame = int(frame)

    def observe_env(self, frame: int, env: Any) -> None:
        # High WRAM ($7E:D820+ for event flags & boss bits) must be read from bank 7E;
        # raw env.get_ram()[0xD820:] is open-bus garbage in stable-retro/snes9x.
        self.observe_wram(frame, ram.read_bank7e_wram(env), env=env)


def audit_tape(rom: Path, path: Path, *, require_clear: bool = False) -> dict[str, Any]:
    tape = RouteTape(path, rom)
    tape.load()
    opposing = opposing_dpad_frames(tape.frames)
    if opposing:
        raise ValueError(f"{opposing} frames contain opposing D-pad inputs")

    checkpoint = tape.checkpoint
    objective_flags = list(checkpoint.get("world", {}).get("objectives", DEFAULT_OBJECTIVES))
    tracker = _MilestoneTracker(objective_flags)

    env = make_maprando_env(rom, skip_dsp=True)
    try:
        tape.replay(InputOnly(env), on_frame=lambda f, _e: tracker.observe_env(f, env))
        state = ram.parse_env_state(env)
        perception = perceive_room(env, RoomLogicIndex.load_default())
        _, _, node = checkpoint["location"]
        steps = checkpoint["steps"]
        if steps:
            last = steps[-1]
            assert state.room_id == (last["dst_room_id"] or last["room_id"])
            assert state.health == last["energy_after"]
        objectives_map = {
            obj: (obj in perception.defeated_boss_flags or obj in tracker.objective_frames)
            for obj in objective_flags
        }
        all_objectives_ok = bool(objective_flags) and all(objectives_map.values())
        mb_defeated = (
            FLAG_MOTHER_BRAIN in perception.defeated_boss_flags
            or tracker.mother_brain_defeated_frame is not None
        )
        escape_started = bool(state.timer_type) or tracker.escape_start is not None
        ship_boarded = tracker.ship_boarded_info is not None
        credits_ok = ram.credits_complete(env) or tracker.credits_frame is not None
        clear_verified = (
            all_objectives_ok
            and mb_defeated
            and escape_started
            and ship_boarded
            and credits_ok
        )
        summary: dict[str, Any] = {
            "tape": str(path),
            "tape_sha256": sha256(path.read_bytes()).hexdigest(),
            "rom_sha256": tape.rom_sha256,
            "power_on_frames": len(tape.frames),
            "matched_boundaries": len(tape.boundaries),
            "state_loads": 0,
            "ram_writes": 0,
            "opposing_dpad_frames": opposing,
            # The replay proves the inputs work, not how they were found. None: the tape does not say.
            "single_shot": is_single_shot(tape.segments),
            "segments": [
                {k: s.get(k) for k in ("started_utc", "code", "options", "start_frame", "wall_s", "attempts")}
                for s in tape.segments
            ],
            "step_attempts": len(steps),
            "step_successes": sum(s["success"] for s in steps),
            "rooms": len(checkpoint["world"]["visited_rooms"]),
            "pickups": [item["item"] for item in checkpoint["items"]],
            "bosses": checkpoint["bosses"],
            "objectives": objectives_map,
            "all_objectives_complete": all_objectives_ok,
            "all_objectives_frame": tracker.all_objectives_frame,
            "objective_frames": tracker.objective_frames,
            "mother_brain": mb_defeated,
            "mother_brain_defeated_frame": tracker.mother_brain_defeated_frame,
            "escape_timer_active": bool(state.timer_type),
            "escape_started": escape_started,
            "escape_start": tracker.escape_start,
            "escape_exited_mb": tracker.escape_exited_mb,
            "ship_boarded": ship_boarded,
            "ship_boarded_info": tracker.ship_boarded_info,
            "credits": credits_ok,
            "credits_frame": tracker.credits_frame,
            "clear_verified": clear_verified,
            "final_room": perception.room_name,
            "final_node": node,
            "final_energy": state.health,
            "max_energy": state.max_health,
        }
        if require_clear and not clear_verified:
            missing = [
                name
                for name, ok in (
                    ("all_objectives", all_objectives_ok),
                    ("mother_brain", mb_defeated),
                    ("escape_started", escape_started),
                    ("ship_boarded", ship_boarded),
                    ("credits", credits_ok),
                )
                if not ok
            ]
            raise ValueError(f"Power-on clear verification failed; missing milestones: {missing}")
        return summary
    finally:
        env.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom", type=Path, help="Seed ROM path")
    parser.add_argument("tape", type=Path, help="Banked .npz tape path")
    parser.add_argument(
        "--require-clear",
        action="store_true",
        help="Exit non-zero unless objectives, MB defeat, escape start, ship boarding, and credits all occurred",
    )
    args = parser.parse_args()
    print(json.dumps(audit_tape(args.rom, args.tape, require_clear=args.require_clear), indent=2))


if __name__ == "__main__":
    main()
