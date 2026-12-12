"""Focused ROM-free unit tests for Plasma -> Ridley (r224-r270) live controllers and policy."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from super_metroid.ram import GameplayPhase, SuperMetroidState
from super_metroid.routes.kpdr.maridia.plasma_return import (
    ROOM_PLASMA_SPARK,
    _EPROJ_DROP_ID,
    _EPROJ_ID,
    _EPROJ_INSTR,
    _EPROJ_PRE,
    _EPROJ_X,
    _EPROJ_Y,
    _INSTR_COLLECTED,
    _PRE_PENDING,
    classify_drop_instr,
    play_boyon_gate_reliable,
    play_plasma_spark_return_reliable,
    scan_enemy_drops,
)
from super_metroid.routes.kpdr.norfair.lower_norfair_approach import (
    ROOM_ACID_STATUE,
    ROOM_KRONIC,
    play_acid_statue_1pb,
    play_kronic_boost_direct,
)
from super_metroid.routes.kpdr.norfair.lower_norfair_gauntlet import (
    ROOM_LN_FARMING,
    ROOM_RED_KIHUNTER,
    ROOM_WASTELAND,
    play_ln_farming_to_ridley,
    play_red_kihunter_direct,
    play_wasteland_direct,
)
from super_metroid.splice.route_policy import (
    SKILL_REGISTRY,
    resolve_skill,
)

NEW_SKILL_IDS: tuple[str, ...] = (
    "maridia.plasma_tutorial_return",
    "maridia.kassiuz_return",
    "maridia.plasma_spark_return_reliable",
    "maridia.toilet_bowl_drop",
    "maridia.oasis_to_west_sand",
    "maridia.west_sand_direct",
    "maridia.lonely_crab_direct",
    "maridia.crab_hole_direct",
    "maridia.boyon_gate_reliable",
    "norfair.warehouse_down_to_business",
    "norfair.frog_save_east",
    "norfair.frog_speedway_east",
    "norfair.un_farm_east",
    "norfair.bubble_bottom_drop",
    "norfair.purple_shaft_return",
    "norfair.magdollite_direct",
    "norfair.kronic_boost_direct",
    "norfair.lava_dive_direct",
    "norfair.ln_elevator_down",
    "norfair.main_hall_west",
    "norfair.acid_statue_1pb",
    "norfair.screw_attack_pickup_and_exit",
    "norfair.gt_supers_pickup",
    "norfair.screw_attack_to_recharge",
    "norfair.gt_recharge_roundtrip",
    "norfair.screw_attack_to_fast_ripper",
    "norfair.fast_ripper_direct",
    "norfair.fast_pillars_direct",
    "norfair.pillar_room_direct",
    "norfair.worst_room_direct",
    "norfair.amphitheatre_direct",
    "norfair.red_kihunter_direct",
    "norfair.wasteland_direct",
    "norfair.metal_pirates_from_door",
    "norfair.plowerhouse_west",
    "norfair.ln_farming_to_ridley",
)


class _FakeWramEnv:
    def __init__(self) -> None:
        self._ram = bytearray(0x20000)

    def write_u16(self, addr: int, val: int) -> None:
        self._ram[addr] = val & 0xFF
        self._ram[addr + 1] = (val >> 8) & 0xFF

    def get_ram(self) -> memoryview:
        return memoryview(self._ram)


def _fake_state(**overrides) -> SuperMetroidState:
    base = SuperMetroidState(
        frame=0,
        game_state=8,
        phase=GameplayPhase.ORDINARY_GAMEPLAY,
        room_id=ROOM_PLASMA_SPARK,
        area_index=4,
        door_transition=0,
        transition_direction=0,
        samus_x=100,
        samus_y=139,
        velocity_x=0,
        velocity_y=0,
        pose=10,
        health=250,
        max_health=399,
        reserve_health=0,
        max_reserve_health=0,
        missiles=14,
        max_missiles=20,
        super_missiles=0,
        max_super_missiles=5,
        power_bombs=0,
        max_power_bombs=5,
        selected_item=0,
        equipped_items=0x332D,
        collected_items=0x332D,
        equipped_beams=0x100B,
        collected_beams=0x100F,
        timer_type=0,
        escape_timer_frames=0,
        escape_timer_seconds=0,
        escape_timer_minutes=0,
        num_enemies=0,
        enemies_killed=0,
        enemy0_x=0,
        enemy0_y=0,
        enemy0_hp=0,
        enemy0_spritemap=0,
        event_flags=(0,) * 8,
        boss_bits=(0,) * 8,
        door_def_ptr=0,
    )
    return replace(base, **overrides)


def test_new_skills_registered_restore_free_and_callable() -> None:
    for skill_id in NEW_SKILL_IDS:
        assert skill_id in SKILL_REGISTRY, skill_id
        entry = SKILL_REGISTRY[skill_id]
        assert entry.restore_free is True, skill_id
        fn, resolved = resolve_skill(skill_id)
        assert resolved == skill_id
        assert callable(fn)


def test_classify_and_scan_enemy_drops_decodes_all_kinds() -> None:
    assert classify_drop_instr(0xEDDD) == "S"
    assert classify_drop_instr(0xEDEA) == "S"
    assert classify_drop_instr(0xEDEB) == "PB"
    assert classify_drop_instr(0xEE0F) == "PB"
    assert classify_drop_instr(0xEDB9) == "M"
    assert classify_drop_instr(0xEDA3) == "bE"
    assert classify_drop_instr(0xED8D) == "sE"

    env = _FakeWramEnv()
    # Slot 0: pending smoke
    env.write_u16(_EPROJ_ID + 0, _EPROJ_DROP_ID)
    env.write_u16(_EPROJ_PRE + 0, _PRE_PENDING)
    env.write_u16(_EPROJ_INSTR + 0, 0x0000)
    # Slot 1: collected drop (ignored)
    env.write_u16(_EPROJ_ID + 2, _EPROJ_DROP_ID)
    env.write_u16(_EPROJ_INSTR + 2, _INSTR_COLLECTED)
    # Slot 2: live Super drop at (120, 144)
    env.write_u16(_EPROJ_ID + 4, _EPROJ_DROP_ID)
    env.write_u16(_EPROJ_PRE + 4, 0x0000)
    env.write_u16(_EPROJ_INSTR + 4, 0xEDE0)
    env.write_u16(_EPROJ_X + 4, 120)
    env.write_u16(_EPROJ_Y + 4, 144)
    # Slot 3: live PB drop at (160, 152)
    env.write_u16(_EPROJ_ID + 6, _EPROJ_DROP_ID)
    env.write_u16(_EPROJ_PRE + 6, 0x0000)
    env.write_u16(_EPROJ_INSTR + 6, 0xEDF0)
    env.write_u16(_EPROJ_X + 6, 160)
    env.write_u16(_EPROJ_Y + 6, 152)

    pending, drops = scan_enemy_drops(env)
    assert pending is True
    assert drops == [(2, 120, 144, "S"), (3, 160, 152, "PB")]


@pytest.mark.parametrize(
    ("fn", "room_id", "kwargs", "substr"),
    [
        (play_kronic_boost_direct, ROOM_KRONIC, {"power_bombs": 0}, "PB>=1"),
        (play_acid_statue_1pb, ROOM_ACID_STATUE, {"power_bombs": 0}, "PB>=1"),
        (play_red_kihunter_direct, ROOM_RED_KIHUNTER, {"power_bombs": 0}, "PB>=1"),
        (play_wasteland_direct, ROOM_WASTELAND, {"power_bombs": 0, "super_missiles": 2}, "PB>=1"),
        (play_wasteland_direct, ROOM_WASTELAND, {"power_bombs": 1, "super_missiles": 0}, "S>=1"),
        (play_ln_farming_to_ridley, ROOM_LN_FARMING, {"super_missiles": 0}, "S>=1"),
        (play_plasma_spark_return_reliable, 0x91F8, {}, "expected room"),
        (play_boyon_gate_reliable, 0x91F8, {}, "expected room"),
    ],
)
def test_resource_and_room_guards_refuse_cleanly(fn, room_id: int, kwargs: dict, substr: str) -> None:
    session = SimpleNamespace(state=_fake_state(room_id=room_id, **kwargs), env=_FakeWramEnv(), frame=0)
    with pytest.raises(RuntimeError, match=substr):
        fn(session)


def test_new_controller_modules_stay_under_1000_loc() -> None:
    root = Path(__file__).resolve().parents[1] / "routes" / "kpdr"
    for rel in (
        "maridia/plasma_return.py",
        "norfair/lower_norfair_approach.py",
        "norfair/lower_norfair_gauntlet.py",
    ):
        lines = (root / rel).read_text(encoding="utf-8").splitlines()
        assert len(lines) <= 1000, f"{rel} has {len(lines)} lines"
