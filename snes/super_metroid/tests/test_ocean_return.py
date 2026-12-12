"""Searched rows 150-154 (Gravity Suit to Hellway): leg starts and the falling Power Bomb. No emulator."""

from __future__ import annotations

from types import SimpleNamespace

from super_metroid.routes.controller_common import MORPH_POSES
from super_metroid.routes.kpdr.wrecked_ship import ocean_return

_SELECT, _DOWN, _X = 2, 5, 9


def test_legs_start_at_the_room_entry() -> None:
    entries = {
        "OCEAN_WEST": (1496, 907), "MOAT_WEST": (472, 139), "KIHUNTER_TO_SHAFT": (728, 139),
        "ELEVATOR_PAD": (103, 94), "CATERPILLAR_DOWN": (128, 683),
    }
    for name, (x, y) in entries.items():
        specs = getattr(ocean_return, name)
        for spec in specs if isinstance(specs, tuple) else (specs,):
            gx, gy = spec.guide[0]
            assert abs(gx - x) <= 24 and abs(gy - y) <= 24, name


def test_power_bomb_is_laid_after_morphing_and_selecting_it() -> None:
    class Session:
        def __init__(self) -> None:
            self.state = SimpleNamespace(pose=1, selected_item=1, power_bombs=2)
            self.pressed: list = []

        def step(self, action, _reason):
            previous = self.pressed[-1] if self.pressed else None
            self.pressed.append(action)
            fresh = lambda button: action[button] and (previous is None or not previous[button])  # noqa: E731
            if fresh(_DOWN) and sum(int(a[_DOWN]) for a in self.pressed) >= 3:
                self.state.pose = min(MORPH_POSES)
            if fresh(_SELECT):
                self.state.selected_item = (self.state.selected_item + 1) % 4
            if fresh(_X) and self.state.pose in MORPH_POSES and self.state.selected_item == 3:
                self.state.power_bombs -= 1
            return self.state

    session = Session()
    ocean_return._lay_power_bomb(session, "test")
    assert session.state.power_bombs == 1
    assert sum(int(a[_SELECT]) for a in session.pressed) == 2
