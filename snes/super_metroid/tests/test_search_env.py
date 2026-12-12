"""Rollout workers' fast core (``make_search_env``) against stable-retro (``make_dev_env``)."""

from __future__ import annotations

import numpy as np
import pytest

# Cover a wait loop, a boss, a scroll-heavy shaft, water and a door-heavy route.
_PINS = (
    "dev_phantoon_entry.state",
    "dev_route_anchor_ridley.state",
    "dev_red_tower_stable.state",
    "dev_route_west_ocean.state",
    "dev_kpdr_kraid_entry.state",
)


@pytest.mark.rom
@pytest.mark.parametrize("pin", _PINS)
def test_rom_search_env_steps_like_the_dev_env(pin: str) -> None:
    """Same buttons through ``env.step``: same save state (bar the renderer's flag) and RAM every frame."""
    from retro_harness import fastcore
    from retro_harness.fastcore.__main__ import render_flag_offset
    from super_metroid.dev.common import make_dev_env, make_search_env, read_state_bytes
    from super_metroid.paths import INTEGRATION_DIR

    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    path = INTEGRATION_DIR / pin
    if not path.is_file():
        pytest.skip(f"{pin} not present in clone")
    start = read_state_bytes(path)
    skip = render_flag_offset(start)
    dev = make_dev_env()
    try:
        dev.reset()
        fast = make_search_env()
        fast.reset()
        assert isinstance(fast, fastcore.FastEnv)
        for env in (dev, fast):
            env.em.set_state(start)
            env.data.update_ram()
        held = np.random.default_rng(len(pin)).integers(0, 2, size=(150, 12), dtype=np.int8)
        for frame, action in enumerate(np.repeat(held, 4, axis=0)):
            dev.step(action)
            fast.step(action)
            a, b = bytearray(dev.em.get_state()), bytearray(fast.em.get_state())
            a[skip] = b[skip] = 0
            assert a == b, f"{pin}: save states differ after frame {frame}"
            assert np.array_equal(dev.get_ram(), fast.get_ram()), f"{pin}: get_ram differs after frame {frame}"
        assert sorted(dev.data.memory.blocks) == sorted(fast.data.memory.blocks)
        assert dev.data.memory.blocks[0x7E0000] == fast.data.memory.blocks[0x7E0000]
    finally:
        dev.close()


@pytest.mark.rom
def test_rom_fast_binary_state_slots_round_trip() -> None:
    """Fast binary ``FSRAW001`` StateSlots save/load matches continuous stepping bit-for-bit."""
    from retro_harness import fastcore
    from retro_harness.fastcore.__main__ import render_flag_offset
    from super_metroid.dev.common import make_search_env, read_state_bytes
    from super_metroid.paths import INTEGRATION_DIR

    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    path = INTEGRATION_DIR / "dev_red_tower_stable.state"
    if not path.is_file():
        pytest.skip("dev_red_tower_stable.state not present in clone")
    start = read_state_bytes(path)
    skip = render_flag_offset(start)
    fast = make_search_env(skip_dsp=False)
    fast.reset()
    held = np.random.default_rng(42).integers(0, 2, size=(15, 12), dtype=np.int8)
    actions = np.repeat(held, 4, axis=0)

    fast.em.set_state(start)
    for act in actions:
        fast.step(act)
    ref = bytearray(fast.em.get_state())
    ref[skip] = 0

    slots = fastcore.StateSlots.create(fast.em.state_size, 2)
    try:
        fast.em.set_state(start)
        for i, act in enumerate(actions):
            if i % 6 == 0:
                slots.save(fast, 0)
                slots.load(fast, 0)
            fast.step(act)
        got = bytearray(fast.em.get_state())
        got[skip] = 0
        assert got == ref
    finally:
        slots.close()
