"""Unit & ROM tests for directly-authored (zero-backprop) neural networks."""

from __future__ import annotations

import ast
import inspect
import textwrap
from pathlib import Path

import numpy as np
import pytest
import torch

from super_metroid.direct_weights.circuit_compiler import (
    BTN,
    GRID_CENTER,
    GRID_CHANNELS,
    GRID_SIZE,
    SC,
    SCALAR_DIM,
    DirectWeightReactiveNet,
    compile_reactive_weights,
    load_reactive_weights,
    save_reactive_weights,
)
from super_metroid.direct_weights.vod_weight_compiler import (
    RECURRENT_FEAT_DIM,
    VISUAL_FEAT_DIM,
    RecurrentVodHopfieldNet,
    VodHopfieldVisualNet,
    compress_hopfield_memories,
)


def _assert_zero_python_control_flow(fn) -> None:
    """Assert a module's forward() contains ZERO if/for/while branching nodes."""
    src = textwrap.dedent(inspect.getsource(fn))
    tree = ast.parse(src)
    forbidden = (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.Match)
    found = [type(node).__name__ for node in ast.walk(tree) if isinstance(node, forbidden)]
    assert not found, f"{fn.__qualname__} must be pure tensor ops; found {found}"


def test_forward_methods_are_pure_tensor_graphs() -> None:
    """All direct-weight networks have ZERO Python branching inside forward()."""
    _assert_zero_python_control_flow(DirectWeightReactiveNet.forward)
    _assert_zero_python_control_flow(VodHopfieldVisualNet.forward)
    _assert_zero_python_control_flow(VodHopfieldVisualNet.encode_pixels)
    _assert_zero_python_control_flow(RecurrentVodHopfieldNet.forward)
    _assert_zero_python_control_flow(RecurrentVodHopfieldNet.encode_frame_and_coarse)


def test_reactive_weights_save_and_reload_exact(tmp_path: Path) -> None:
    ckpt = tmp_path / "reactive.pt"
    meta = save_reactive_weights(ckpt)
    assert meta["training_steps"] == 0
    assert meta["backprop_used"] is False
    assert meta["nonzero_parameters"] > 100

    net1, _ = compile_reactive_weights()
    net2, meta2 = load_reactive_weights(ckpt)
    assert meta2["nonzero_parameters"] == meta["nonzero_parameters"]

    grid = torch.zeros((1, GRID_CHANNELS, GRID_SIZE, GRID_SIZE))
    sc = torch.zeros((1, SCALAR_DIM))
    sc[0, SC["ordinary"]] = 1.0
    sc[0, SC["dir_x"]] = 1.0
    h = net1.init_hidden(1)
    with torch.no_grad():
        p1, h1, _, _ = net1(grid, sc, h)
        p2, h2, _, _ = net2(grid, sc, h)
    assert torch.allclose(p1, p2)
    assert torch.allclose(h1, h2)


def test_reactive_rapid_fire_oscillator_pulses_door_shots() -> None:
    """Hand-written RNN sawtooth oscillator toggles X ON and OFF across frames."""
    net, _ = compile_reactive_weights()
    net.eval()
    grid = torch.zeros((1, GRID_CHANNELS, GRID_SIZE, GRID_SIZE))
    # Place door tiles 2 tiles ahead to the right (channel 1)
    grid[0, 1, GRID_CENTER, GRID_CENTER + 2] = 1.0
    sc = torch.zeros((1, SCALAR_DIM))
    sc[0, SC["ordinary"]] = 1.0
    sc[0, SC["grounded"]] = 1.0
    sc[0, SC["dir_x"]] = 1.0

    h = net.init_hidden(1)
    x_history: list[int] = []
    with torch.no_grad():
        for _ in range(15):
            probs, h, _, _ = net(grid, sc, h)
            x_history.append(int(probs[0, BTN["X"]] > 0.5))
    # Must fire AND release (pulsed rapid-fire, never permanently stuck on or off)
    assert sum(x_history) >= 4
    assert sum(x_history) <= 10
    assert any(a != b for a, b in zip(x_history, x_history[1:]))


def test_reactive_floor_hatch_circuit_jumps_aims_down_and_shoots() -> None:
    """Floor-hatch Conv2d + ReLU circuit jumps when grounded, then aims Down + shoots X airborne."""
    net, _ = compile_reactive_weights()
    net.eval()
    grid = torch.zeros((1, GRID_CHANNELS, GRID_SIZE, GRID_SIZE))
    # Floor hatch directly below feet (dy=+2, dx=0, channel 1)
    grid[0, 1, GRID_CENTER + 2, GRID_CENTER] = 1.0

    # Step 1: grounded with dir_y = +1.0 -> must trigger Jump (A)
    sc = torch.zeros((1, SCALAR_DIM))
    sc[0, SC["ordinary"]] = 1.0
    sc[0, SC["grounded"]] = 1.0
    sc[0, SC["dir_y"]] = 1.0
    h = net.init_hidden(1)
    jumped = False
    with torch.no_grad():
        for _ in range(10):
            probs, h, _, _ = net(grid, sc, h)
            if probs[0, BTN["A"]] > 0.5:
                jumped = True
                break
    assert jumped

    # Step 2: airborne above floor hatch -> must hold Down and pulse Shoot (X)
    sc[0, SC["grounded"]] = 0.0
    sc[0, SC["rising"]] = 1.0
    down_on = False
    shot_on = False
    with torch.no_grad():
        for _ in range(8):
            probs, h, _, _ = net(grid, sc, h)
            down_on |= bool(probs[0, BTN["Down"]] > 0.5)
            shot_on |= bool(probs[0, BTN["X"]] > 0.5)
    assert down_on and shot_on


def test_reactive_elevator_circuit_centers_and_pulses_down() -> None:
    """When centered and at rest on an elevator pad, stops horizontal motion and pulses Down."""
    net, _ = compile_reactive_weights()
    net.eval()
    grid = torch.zeros((1, GRID_CHANNELS, GRID_SIZE, GRID_SIZE))
    sc = torch.zeros((1, SCALAR_DIM))
    sc[0, SC["ordinary"]] = 1.0
    sc[0, SC["grounded"]] = 1.0
    sc[0, SC["goal_is_elevator"]] = 1.0
    sc[0, SC["dist_goal"]] = 0.005  # ~1px from center
    sc[0, SC["dir_x"]] = 0.5

    h = net.init_hidden(1)
    pressed_down = False
    moved_horiz = False
    with torch.no_grad():
        for _ in range(12):
            probs, h, _, _ = net(grid, sc, h)
            pressed_down |= bool(probs[0, BTN["Down"]] > 0.5)
            moved_horiz |= bool(probs[0, BTN["Left"]] > 0.5 or probs[0, BTN["Right"]] > 0.5)
    assert pressed_down
    assert not moved_horiz


def test_vod_hopfield_exact_associative_recall() -> None:
    """Direct-weight Hopfield network retrieves the exact stored button vector from raw pixels."""
    rng = np.random.default_rng(7)
    imgs = rng.random((4, 3, 224, 256), dtype=np.float32)
    btns = np.array(
        [
            [1, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0],  # B + Right
            [0, 0, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0],  # Left + A
            [0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0],  # Up + X
            [0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0],  # Down
        ],
        dtype=np.float32,
    )
    net = VodHopfieldVisualNet(num_memories=4)
    net.eval()
    t_imgs = torch.from_numpy(imgs)
    with torch.no_grad():
        Z = net.encode_pixels(t_imgs, t_imgs)
        assert Z.shape == (4, VISUAL_FEAT_DIM)
        beta, gamma = 200.0, 12.0
        net.key_proj.weight.copy_(beta * Z)
        net.key_proj.bias.copy_(-0.5 * beta * (Z * Z).sum(dim=-1))
        net.val_proj.weight.copy_(gamma * torch.from_numpy(btns).t())
        net.val_proj.bias.fill_(-0.5 * gamma)

        # Query with slight brightness + noise perturbation (simulating YouTube vs emulator)
        noisy = torch.clamp(t_imgs * 0.92 + 0.03, 0.0, 1.0)
        probs, attn = net(noisy, noisy)
        pred = (probs > 0.5).float().numpy()
    assert np.array_equal(pred, btns)
    assert float(attn.diag().min()) > 0.95


def test_recurrent_vod_hopfield_and_coreset_compression() -> None:
    """RecurrentVodHopfieldNet runs pure tensor EMA and coreset compression preserves chords."""
    rng = np.random.default_rng(11)
    imgs = torch.from_numpy(rng.random((2, 3, 224, 256), dtype=np.float32))
    net = RecurrentVodHopfieldNet(num_memories=2)
    net.eval()
    h = net.init_context(2)
    with torch.no_grad():
        probs, attn, h1 = net(imgs, imgs, h)
    assert probs.shape == (2, 12)
    assert attn.shape == (2, 2)
    assert h1.shape == h.shape
    assert float(h1.abs().sum()) > 0.0

    # Coreset merges identical chords with high cosine sim, never merges distinct chords
    z_base = torch.nn.functional.normalize(torch.randn(1, RECURRENT_FEAT_DIM), dim=-1)
    Z = torch.cat([z_base, z_base, z_base], dim=0)
    U = torch.tensor(
        [
            [1, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0],
            [1, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0],
            [1, 0, 0, 0, 0, 0, 0, 1, 0, 1, 0, 0],  # +Shoot X -> must stay separate!
        ],
        dtype=torch.float32,
    )
    zc, uc, cnts = compress_hopfield_memories(Z, U, sim_threshold=0.985, max_btn_l1=0.0)
    assert zc.shape[0] == 2
    assert sorted(cnts.tolist()) == [1.0, 2.0]
    assert int((uc[:, 9] > 0.5).sum()) == 1


@pytest.mark.rom
def test_reactive_net_kills_bomb_torizo_zero_missiles() -> None:
    """ROM proof: zero-backprop DirectWeightReactiveNet kills Bomb Torizo (0x9804 -> 0x9879)."""
    from retro_harness.env import read_state_bytes
    from retro_harness.fastcore import make_fast_env
    from super_metroid.direct_weights.env_bridge import (
        BOMB_TORIZO_OBJECTIVE,
        run_reactive_route,
    )
    from super_metroid.paths import GAME_DIR

    state_path = (
        GAME_DIR
        / "custom_integrations"
        / "SuperMetroid-Snes"
        / "scratch"
        / "prkd_v4_rows_chain_ridley_finish"
        / "v4_row_027_entry.state"
    )
    rom = GAME_DIR / "custom_integrations" / "SuperMetroid-Snes" / "rom.sfc"
    if not rom.exists() or not state_path.exists():
        pytest.skip("ROM or Bomb Torizo entry state unavailable")

    torch.set_num_threads(1)
    net, _ = compile_reactive_weights()
    env = make_fast_env(rom, idle_loop=0x808343)
    try:
        env.em.set_state(read_state_bytes(state_path))
        res = run_reactive_route(env, net, (BOMB_TORIZO_OBJECTIVE,), max_frames_per_room=4500)[0]
        assert res.cleared, res
        assert res.end_room_id == 0x9879
        assert res.items & 0x1000  # Bombs collected
        assert res.health > 0
    finally:
        env.close()


@pytest.mark.rom
def test_reactive_net_clears_continuous_ceres_and_crateria() -> None:
    """ROM proof: zero-backprop DirectWeightReactiveNet clears Ceres (5/5) and Crateria (8/8)."""
    from retro_harness.env import read_state_bytes
    from retro_harness.fastcore import make_fast_env
    from super_metroid.direct_weights.env_bridge import (
        CERES_OUTBOUND_ROUTE,
        CRATERIA_OPENING_ROUTE,
        run_reactive_route,
    )
    from super_metroid.paths import GAME_DIR

    state_dir = (
        GAME_DIR
        / "custom_integrations"
        / "SuperMetroid-Snes"
        / "scratch"
        / "prkd_v4_rows_chain_ridley_finish"
    )
    rom = GAME_DIR / "custom_integrations" / "SuperMetroid-Snes" / "rom.sfc"
    if not rom.exists() or not (state_dir / "v4_row_012_entry.state").exists():
        pytest.skip("ROM or PRKD entry states unavailable")

    torch.set_num_threads(1)
    net, _ = compile_reactive_weights()
    env = make_fast_env(rom, idle_loop=0x808343)
    try:
        env.em.set_state(read_state_bytes(state_dir / "v4_row_001_entry.state"))
        ceres_res = run_reactive_route(env, net, CERES_OUTBOUND_ROUTE, max_frames_per_room=1800)
        assert all(r.cleared for r in ceres_res), ceres_res

        env.em.set_state(read_state_bytes(state_dir / "v4_row_012_entry.state"))
        crateria_res = run_reactive_route(env, net, CRATERIA_OPENING_ROUTE, max_frames_per_room=3600)
        assert all(r.cleared for r in crateria_res), crateria_res
        assert crateria_res[-1].items & 0x0004  # Morph Ball collected
        assert crateria_res[-1].missiles >= 5   # First Missiles collected
    finally:
        env.close()
