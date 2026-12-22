"""Searched rows 150-154 (Gravity Suit to Hellway): leg starts and the falling Power Bomb. No emulator."""

from __future__ import annotations

from types import SimpleNamespace

from super_metroid.routes.controller_common import MORPH_POSES
from super_metroid.routes.rooms.wrecked_ship import ocean_return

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


def test_hellway_door_settle_holds_left_and_run() -> None:
    class Session:
        def __init__(self) -> None:
            self.n = 0
            self.pressed: list = []
            self.state = SimpleNamespace(room_id=ocean_return.ROOM_CATERPILLAR, game_state=11, door_transition=1)

        def step(self, action, _reason):
            self.pressed.append(action)
            self.n += 1
            if self.n >= 4:
                self.state = SimpleNamespace(room_id=ocean_return.ROOM_HELLWAY, game_state=8, door_transition=0)
            return self.state

    sess = Session()
    end = ocean_return._settle_hellway_holding_left(sess, "test")
    assert end.room_id == ocean_return.ROOM_HELLWAY
    assert len(sess.pressed) == 4
    # Index 0 is B (run), index 6 is LEFT.
    assert all(int(a[0]) == 1 and int(a[6]) == 1 for a in sess.pressed)


def test_fast_moonfall_specs_and_early_econ_exports() -> None:
    from super_metroid.routes.rooms.brinstar import early_brinstar
    from super_metroid.routes.rooms.crateria import terminator_descent

    assert ocean_return._KIHUNTER_DESCENT_FAST.moonfall is True
    assert ocean_return._CATERPILLAR_FAST_DROP.moonfall is True
    assert callable(terminator_descent.play_prkd_green_pirates_clean)
    assert callable(early_brinstar.play_ghz_to_noob_zeni_clean)
