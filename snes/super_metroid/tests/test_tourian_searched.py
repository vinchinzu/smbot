"""Tourian search specs, the red hatch run, profiles and the PRKD Baby skip."""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from super_metroid.paths import GAME_DIR
from super_metroid.routes.rooms.tourian import searched
from super_metroid.splice.route_policy import resolve_skill

_A_BUTTON, _SELECT, _X = 8, 2, 9


@pytest.mark.rom
@pytest.mark.parametrize(("pin", "offset"), [
    ("prkd_v5_first_w4_suffix/v4_row_191_entry.state", 0),
    ("prkd_v2_rows/v2_row_191_entry.state", 9),
    ("prkd_v1_phantoon_rows/r_row_191_entry_ridley_stock.state", 41),
])
def test_baby_skip_survives_the_door_fade(pin, offset):
    from retro_harness.env import read_state_bytes
    from super_metroid.dev.common import make_dev_env
    from super_metroid.paths import INTEGRATION_DIR
    from super_metroid.ram import read_wram_u16
    from super_metroid.splice.assemble import _chain_session, _guard_writes

    path = INTEGRATION_DIR / "scratch" / pin
    if not path.is_file():
        pytest.skip(f"local PRKD entry missing: {pin}")
    env = make_dev_env(backend="snes9x")
    env.reset()
    restore = _guard_writes(env)
    try:
        env.em.set_state(read_state_bytes(path))
        env.data.update_ram()
        for _ in range(offset):  # perturb the test input before the skill starts
            env.step(np.zeros(12, dtype=np.int8))
        session = _chain_session(env)
        entry = session.state
        leave = searched.play_big_boy_skip(session)
        assert (leave.room_id, leave.game_state, leave.door_transition) == (0xDCFF, 8, 0)
        assert read_wram_u16(env, 0x0A66) == 0  # a fadeout grab leaves permanent slowdown
        assert leave.health == entry.health
        assert (leave.missiles, leave.super_missiles, leave.power_bombs) == (
            entry.missiles, entry.super_missiles, entry.power_bombs
        )
        assert session.frame < 1850
        assert searched._walks_on(session)
    finally:
        restore()
        env.close()


def test_legs_start_at_the_room_entry() -> None:
    entries = {
        "HOPPER_WEST": (361, 95),
        "DUST_WEST": (471, 142),
        "BIG_BOY_EXIT": (435, 179),
        "SEAWEED_DOWN": (216, 125),
        "RECHARGE_EXIT": (75, 171),
        "SEAWEED_APPROACH": (39, 395),
        "EYE_APPROACH": (39, 141),
    }
    for name, (x, y) in entries.items():
        specs = getattr(searched, name)
        for spec in specs if isinstance(specs, tuple) else (specs,):
            gx, gy = spec.guide[0]
            assert abs(gx - x) <= 8 and abs(gy - y) <= 8, name
    # A shot on the way to the eye would waste the selected Super.
    assert not any("X" in chord for spec in searched.EYE_APPROACH for chord in spec.chords)


def test_red_hatch_run_selects_a_super_and_fires_it_once(monkeypatch) -> None:
    pressed: list[np.ndarray] = []
    monkeypatch.setattr(searched, "wait_ordinary_room", lambda *_a, **_k: None)

    class Session:
        state = SimpleNamespace(
            room_id=searched.ROOM_SEAWEED, game_state=8, door_transition=0, samus_x=180, selected_item=0
        )

        def step(self, action, _reason):
            pressed.append(action)
            state = self.state
            selects = sum(int(a[_SELECT]) for a in pressed)
            state.selected_item = min(selects, 2)
            state.samus_x += 2
            if state.samus_x >= 236:
                state.room_id = searched.ROOM_EYE_DOOR
            return state

    searched._red_hatch(Session(), (178, 200, 4))
    shots = [i for i, a in enumerate(pressed) if a[_X]]
    assert len(shots) == 1
    assert sum(int(a[_SELECT]) for a in pressed[: shots[0]]) == 2
    assert sum(int(a[_A_BUTTON]) for a in pressed) == 4


def test_v11_replays_no_tape_from_hopper_to_the_eye_door() -> None:
    profile = json.loads((GAME_DIR / "policies/route_profiles/v11_mainline.json").read_text())
    covered: set[int] = set()
    for rule in profile["rules"]:
        if rule.get("enabled", True) and 320 <= rule["start_row"] <= 327:
            assert rule["mode"] == "skill", rule["rule_id"]
            resolve_skill(rule["target"])
            covered.update(range(rule["start_row"], rule["end_row"] + 1))
    assert covered == set(range(320, 328))
