"""Analytical neural-circuit compiler: hand-writes every weight & bias directly.

ZERO gradient descent, ZERO backpropagation, ZERO optimizer, ZERO Python
``if``/``else``/``for`` inside ``DirectWeightReactiveNet.forward()``.

How the math works
------------------
1. **Spatial Receptive Fields** (``nn.Conv2d(3, 24, kernel_size=13)`` + ReLU):
   Hand-authored 13×13 kernels over the 3-channel local tile window centered on
   Samus (channel 0 = solid terrain, channel 1 = door tiles, channel 2 = enemies).
   Each channel acts like a biological receptive field (wall ahead, low step,
   pit ahead, ceiling overhead, morph tunnel, door ahead, enemy in front/above).

2. **Exact Piecewise-Linear ReLU Logic Gates** (``nn.Linear`` + ReLU):
   - Sharp step gate ``step(z > θ)``: ``ReLU(k * (z - θ))`` (used with capping or
     large slope ``k`` into Layer 2 / Sigmoid logits).
   - Logical AND of ``n`` binary gates ``g_1..g_n``: ``ReLU(k * (Σ g_i - n + 0.5))``
     with inhibitory inputs getting weight ``-k``.
   - Logical NOT of gate ``g``: weight ``-k`` with bias ``+0.5 * k``.

3. **Recurrent Neural Oscillators & Timers** (``nn.Linear`` + clamped ReLU):
   Updated purely via ``h_next = ReLU(z) - ReLU(z - 1)`` (exact ``[0, 1]`` clamp
   using ONLY ReLU!):
   - Rapid-fire beam/missile oscillator (sawtooth counter: 3 frames OFF, 2 ON).
   - Morph double-tap Down oscillator (5 frames OFF, 4 ON -> crouch then morph).
   - Unmorph double-tap Up oscillator.
   - Jump landing-release cooldown (holds A during jump ascent, forces a clean
     2-frame release on landing so Samus re-jumps instead of locking A).
   - Stuck integrator + unstuck escape maneuver timer.
   - Weapon-select toggle oscillator (Select pulse when missiles needed).
   - Boss combat rhythm oscillator.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F

SNES12_NAMES: tuple[str, ...] = (
    "B",
    "Y",
    "Select",
    "Start",
    "Up",
    "Down",
    "Left",
    "Right",
    "A",
    "X",
    "L",
    "R",
)
BTN: dict[str, int] = {name: i for i, name in enumerate(SNES12_NAMES)}
N_BUTTONS = 12

GRID_CHANNELS = 3
GRID_SIZE = 13
GRID_CENTER = GRID_SIZE // 2  # 6

# Named scalar observation indices (length 32)
SCALAR_NAMES: tuple[str, ...] = (
    "dir_x",             # 0: BFS corridor compass X in [-1, 1]
    "dir_y",             # 1: BFS corridor compass Y in [-1, 1] (+1 down, -1 up)
    "dist_goal",         # 2: distance to target / 256.0
    "dx_goal",           # 3: (target_x - samus_x) / 128.0 clipped [-2, 2]
    "dy_goal",           # 4: (target_y - samus_y) / 128.0 clipped [-2, 2]
    "facing_right",      # 5: 1.0 if facing right
    "facing_left",       # 6: 1.0 if facing left
    "grounded",          # 7: 1.0 if vertical_direction == 0
    "rising",            # 8: 1.0 if vertical_direction == 1
    "falling",           # 9: 1.0 if vertical_direction == 2
    "morphed",           # 10: 1.0 if in Morph Ball
    "crouched",          # 11: 1.0 if crouched
    "wall_latched",      # 12: 1.0 if wall-jump latch pose
    "vx_abs",            # 13: min(1.0, (|vx| + |momentum_x|) / 4.0)
    "vy_abs",            # 14: min(1.0, |vy| / 4.0)
    "ordinary",          # 15: 1.0 if gs == 8 and door_transition == 0
    "door_trans",        # 16: 1.0 if door_transition != 0
    "has_morph",         # 17: 1.0 if Morph Ball collected
    "has_bombs",         # 18: 1.0 if Bombs collected
    "has_missiles",      # 19: 1.0 if missiles > 0
    "missile_selected",  # 20: 1.0 if selected_item == 1
    "goal_is_elevator",  # 21: 1.0 if target is elevator pad
    "goal_is_item",      # 22: 1.0 if target is item pickup
    "goal_is_boss",      # 23: 1.0 if target is boss fight
    "enemy_present",     # 24: 1.0 if living enemy within 180px
    "enemy_dx",          # 25: (enemy_x - samus_x) / 128.0 clipped [-2, 2]
    "enemy_dy",          # 26: (enemy_y - samus_y) / 128.0 clipped [-2, 2]
    "enemy_close",       # 27: 1.0 if living enemy within 64px
    "invuln",            # 28: 1.0 if invincibility_timer > 0
    "health_low",        # 29: 1.0 if health < 35
    "want_morph_hint",   # 30: 1.0 if corridor ahead requires 1-tile morph height
    "door_needs_missile",  # 31: 1.0 if target door is red/missile hatch
)
SCALAR_DIM = len(SCALAR_NAMES)
SC: dict[str, int] = {name: i for i, name in enumerate(SCALAR_NAMES)}

# Named spatial Conv2d receptive fields (24 filters)
CONV_NAMES: tuple[str, ...] = (
    "wall_r_near",       # 0: solid at dx=+1, dy in [-1, 0, +1]
    "wall_r_far",        # 1: solid at dx=+2, dy in [-1, 0, +1]
    "wall_l_near",       # 2: solid at dx=-1, dy in [-1, 0, +1]
    "wall_l_far",        # 3: solid at dx=-2, dy in [-1, 0, +1]
    "wall_r_high",       # 4: solid at dx in [+1,+2], dy in [-3,-2]
    "wall_l_high",       # 5: solid at dx in [-2,-1], dy in [-3,-2]
    "pit_r",             # 6: empty floor at dx=+1..+2, dy=+2 (floor missing ahead right)
    "pit_l",             # 7: empty floor at dx=-2..-1, dy=+2 (floor missing ahead left)
    "ceiling_close",     # 8: solid directly above head (dx=0, dy=-2)
    "floor_here",        # 9: solid under feet (dx=0, dy=+2)
    "morph_gap_r",       # 10: 1-tile tunnel ahead right (solid at dy=0, open at dy=+1, solid at dy=+2)
    "morph_gap_l",       # 11: 1-tile tunnel ahead left
    "morph_ceil_now",    # 12: solid right above morph ball (dx in [-1,0,+1], dy in [-1,0])
    "door_r",            # 13: door tile ahead right (dx in [+1..+5], dy in [-2..+2])
    "door_l",            # 14: door tile ahead left (dx in [-5..-1], dy in [-2..+2])
    "door_very_close_r",  # 15: door tile at dx in [+1..+3]
    "door_very_close_l",  # 16: door tile at dx in [-3..-1]
    "door_above",        # 17: door tile above (dy in [-4..-1])
    "enemy_grid_r",      # 18: enemy tile in front right
    "enemy_grid_l",      # 19: enemy tile in front left
    "enemy_grid_up",     # 20: enemy tile overhead
    "shaft_below",       # 21: open air below feet (dx=0, dy=+2..+3)
    "wall_touch_r",      # 22: solid immediately right at torso (dx=+1, dy=0)
    "wall_touch_l",      # 23: solid immediately left at torso (dx=-1, dy=0)
    "door_below",        # 24: floor hatch / shootable block directly below feet
)
CONV_DIM = len(CONV_NAMES)
CV: dict[str, int] = {name: i for i, name in enumerate(CONV_NAMES)}

# Named recurrent hidden state slots (16 neurons, all in [0, 1])
HIDDEN_NAMES: tuple[str, ...] = (
    "h_shoot_osc",      # 0: rapid-fire sawtooth (period 5)
    "h_down_osc",       # 1: morph double-tap Down sawtooth (period 10)
    "h_up_osc",         # 2: unmorph double-tap Up sawtooth (period 10)
    "h_jump_cd",        # 3: post-landing A-release cooldown
    "h_jump_hold",      # 4: jump ascent hold latch
    "h_stuck",          # 5: zero-velocity stuck integrator
    "h_unstuck_timer",  # 6: active unstuck maneuver countdown
    "h_unstuck_flip",   # 7: toggles unstuck left/right bias
    "h_select_osc",     # 8: slow weapon-select sawtooth
    "h_boss_osc",       # 9: boss jump/dodge rhythm sawtooth
    "h_prev_a",         # 10: previous frame jump A output
    "h_gnd_jump_osc",   # 11: grounded jump re-tap oscillator (prevents A-lock on ledges)
    "h_boss_cross_r",   # 12: boss cross-over leap right latch timer
    "h_boss_cross_l",   # 13: boss cross-over leap left latch timer
    "h_spare_14",       # 14
    "h_spare_15",       # 15
)
HIDDEN_STATE_DIM = len(HIDDEN_NAMES)
HD: dict[str, int] = {name: i for i, name in enumerate(HIDDEN_NAMES)}

# Layer widths
L1_DIM = 112  # Predicates / threshold neurons (clamped to [0, 1] via 2-sided ReLU)
L2_DIM = 112  # Rule conjunction / inhibition gates (clamped to [0, 1] via 2-sided ReLU)


def _clip01_relu(x: torch.Tensor) -> torch.Tensor:
    """Exact [0, 1] hard-clamp constructed purely from ReLU: ReLU(x) - ReLU(x - 1)."""
    return F.relu(x) - F.relu(x - 1.0)


class DirectWeightReactiveNet(nn.Module):
    """Pure tensor neural network (Conv2d + MLP + RNN) with hand-authored weights.

    ZERO Python control flow (no ``if``, ``else``, ``for``, ``while``) inside
    ``forward()``. Every decision emerges strictly from matrix multiplications,
    convolutions, ReLU, and Sigmoid.
    """

    def __init__(self) -> None:
        super().__init__()
        self.spatial_conv = nn.Conv2d(
            GRID_CHANNELS, CONV_DIM, kernel_size=GRID_SIZE, stride=1, padding=0
        )
        in1_dim = CONV_DIM + SCALAR_DIM + HIDDEN_STATE_DIM  # 24 + 32 + 16 = 72
        self.layer1 = nn.Linear(in1_dim, L1_DIM)
        self.layer2 = nn.Linear(L1_DIM, L2_DIM)
        self.motor_head = nn.Linear(L2_DIM, N_BUTTONS)
        # RNN transition reads [conv, scalars, h_prev, l1, l2] -> h_next
        rnn_in_dim = in1_dim + L1_DIM + L2_DIM  # 72 + 96 + 96 = 264
        self.rnn_head = nn.Linear(rnn_in_dim, HIDDEN_STATE_DIM)

    def init_hidden(self, batch_size: int = 1, device: torch.device | None = None) -> torch.Tensor:
        return torch.zeros((batch_size, HIDDEN_STATE_DIM), dtype=torch.float32, device=device)

    def forward(
        self,
        grid: torch.Tensor,
        scalars: torch.Tensor,
        h_prev: torch.Tensor,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        """Pure forward pass: returns (button_probs, h_next, l1_act, l2_act)."""
        conv_feat = _clip01_relu(self.spatial_conv(grid).flatten(1))
        x = torch.cat((conv_feat, scalars, h_prev), dim=-1)
        l1 = _clip01_relu(self.layer1(x))
        l2 = _clip01_relu(self.layer2(l1))
        btn_probs = torch.sigmoid(self.motor_head(l2))
        rnn_in = torch.cat((x, l1, l2), dim=-1)
        h_next = _clip01_relu(self.rnn_head(rnn_in))
        return btn_probs, h_next, l1, l2


# ---------------------------------------------------------------------------
# Analytical Weight Compiler (writes every weight & bias explicitly)
# ---------------------------------------------------------------------------


class _LayerBuilder:
    """Named-neuron helper that compiles symbolic logic into exact Linear weights."""

    def __init__(self, in_map: dict[str, int], max_out: int, *, in_dim: int | None = None) -> None:
        self.in_map = in_map
        self.max_out = max_out
        width = len(in_map) if in_dim is None else int(in_dim)
        self.W = torch.zeros((max_out, width), dtype=torch.float32)
        self.b = torch.zeros((max_out,), dtype=torch.float32)
        self.out_map: dict[str, int] = {}
        self._next = 0

    def add(self, name: str, weights: dict[str, float], bias: float = 0.0) -> int:
        if name in self.out_map:
            raise ValueError(f"duplicate neuron name: {name}")
        if self._next >= self.max_out:
            raise RuntimeError(f"layer overflow (> {self.max_out} neurons) adding {name}")
        idx = self._next
        self._next += 1
        self.out_map[name] = idx
        for src, w in weights.items():
            self.W[idx, self.in_map[src]] = float(w)
        self.b[idx] = float(bias)
        return idx

    def step_gt(self, name: str, src: str, thresh: float, gain: float = 20.0) -> int:
        """Crisp indicator: 1 when src > thresh, 0 when src < thresh."""
        return self.add(name, {src: gain}, bias=-gain * thresh)

    def step_lt(self, name: str, src: str, thresh: float, gain: float = 20.0) -> int:
        """Crisp indicator: 1 when src < thresh, 0 when src > thresh."""
        return self.add(name, {src: -gain}, bias=gain * thresh)

    def logic_and(
        self,
        name: str,
        pos: tuple[str, ...] = (),
        neg: tuple[str, ...] = (),
        gain: float = 10.0,
    ) -> int:
        """Exact binary AND over pos (all must be ~1) and NOT neg (all must be ~0)."""
        w: dict[str, float] = {}
        for s in pos:
            w[s] = w.get(s, 0.0) + gain
        for s in neg:
            w[s] = w.get(s, 0.0) - gain
        bias = -gain * (len(pos) - 0.5)
        return self.add(name, w, bias=bias)

    def logic_or(
        self,
        name: str,
        pos: tuple[str, ...] = (),
        neg: tuple[str, ...] = (),
        gain: float = 10.0,
    ) -> int:
        """Binary OR over pos, inhibited if any neg is ~1."""
        w: dict[str, float] = {}
        for s in pos:
            w[s] = w.get(s, 0.0) + gain
        for s in neg:
            w[s] = w.get(s, 0.0) - gain * max(1.0, float(len(pos)))
        bias = -0.4 * gain
        return self.add(name, w, bias=bias)


def _write_spatial_conv_weights(conv: nn.Conv2d) -> None:
    """Write all 24 hand-authored 13×13 spatial receptive field kernels."""
    W = torch.zeros_like(conv.weight)
    b = torch.zeros_like(conv.bias)
    c = GRID_CENTER  # 6

    def put(filt: str, ch: int, dy: int, dx: int, val: float) -> None:
        W[CV[filt], ch, c + dy, c + dx] = val

    # 0, 1: Solid wall immediately right (dx=+1) and near right (dx=+2), torso/head/leg
    for dy in (-1, 0, 1):
        put("wall_r_near", 0, dy, 1, 1.0)
        put("wall_r_far", 0, dy, 2, 1.0)
        put("wall_l_near", 0, dy, -1, 1.0)
        put("wall_l_far", 0, dy, -2, 1.0)
    # Suppress door-cap false wall detection when door is directly behind the cap
    for dy in (-1, 0, 1):
        put("wall_r_near", 1, dy, 2, -2.0)
        put("wall_l_near", 1, dy, -2, -2.0)

    # 4, 5: Tall wall / ledge overhead ahead
    for dy in (-3, -2):
        for dx in (1, 2):
            put("wall_r_high", 0, dy, dx, 0.6)
            put("wall_l_high", 0, dy, -dx, 0.6)

    # 6, 7: Pit ahead (floor solid under Samus at dy=+2, dx=0, AND floor MISSING at dx=±1,±2)
    # Output = clip01(1.5 - 1.5*solid(dy=+2,dx=+1) - 1.5*solid(dy=+2,dx=+2) + 1.0*solid(dy=+2,dx=0) - 1.2)
    # Wait: simplify cleanly: pit_r fires when solid(0,+2)=1 AND solid(+1,+2)=0 AND solid(+2,+2)=0
    put("pit_r", 0, 2, 0, 2.0)
    put("pit_r", 0, 2, 1, -2.0)
    put("pit_r", 0, 2, 2, -2.0)
    b[CV["pit_r"]] = -1.0  # 2*1 - 0 - 0 - 1 = +1 if floor here & gap ahead; <= -1 otherwise

    put("pit_l", 0, 2, 0, 2.0)
    put("pit_l", 0, 2, -1, -2.0)
    put("pit_l", 0, 2, -2, -2.0)
    b[CV["pit_l"]] = -1.0

    # 8: Ceiling directly overhead (dy=-2, dx=0)
    put("ceiling_close", 0, -2, 0, 1.5)
    b[CV["ceiling_close"]] = -0.3

    # 9: Floor directly under feet (dy=+2, dx=0)
    put("floor_here", 0, 2, 0, 1.5)
    b[CV["floor_here"]] = -0.3

    # 10, 11: 1-tile morph tunnel ahead right/left:
    # Solid at torso/head (dy=-1, 0), AIR at feet (dy=+1), solid floor below (dy=+2)
    for dx in (1, 2):
        put("morph_gap_r", 0, 0, dx, 1.2)
        put("morph_gap_r", 0, 1, dx, -3.0)
        put("morph_gap_r", 0, 2, dx, 0.8)
        put("morph_gap_r", 1, 1, dx, -3.0)  # not a door
        put("morph_gap_l", 0, 0, -dx, 1.2)
        put("morph_gap_l", 0, 1, -dx, -3.0)
        put("morph_gap_l", 0, 2, -dx, 0.8)
        put("morph_gap_l", 1, 1, -dx, -3.0)
    b[CV["morph_gap_r"]] = -1.3
    b[CV["morph_gap_l"]] = -1.3

    # 12: Solid ceiling directly above morph ball (dx=0 only, so she can unmorph outside a tunnel!)
    put("morph_ceil_now", 0, -1, 0, 1.5)
    put("morph_ceil_now", 0, -2, 0, 1.2)
    b[CV["morph_ceil_now"]] = -0.4

    # 13, 14: Door tile ahead right/left (within 1..6 tiles horizontally, -2..+2 vertically)
    for dx in range(1, 7):
        for dy in (-2, -1, 0, 1, 2):
            put("door_r", 1, dy, dx, 1.0)
            put("door_l", 1, dy, -dx, 1.0)
    # 15, 16: Door very close (1..3 tiles)
    for dx in (1, 2, 3):
        for dy in (-1, 0, 1):
            put("door_very_close_r", 1, dy, dx, 1.0)
            put("door_very_close_l", 1, dy, -dx, 1.0)

    # 17: Door above
    for dy in (-4, -3, -2, -1):
        for dx in (-2, -1, 0, 1, 2):
            put("door_above", 1, dy, dx, 1.0)

    # 18, 19, 20: Enemy in grid right/left/above
    for dx in range(1, 6):
        for dy in (-1, 0, 1):
            put("enemy_grid_r", 2, dy, dx, 1.5)
            put("enemy_grid_l", 2, dy, -dx, 1.5)
    for dy in (-5, -4, -3, -2, -1):
        for dx in (-1, 0, 1):
            put("enemy_grid_up", 2, dy, dx, 1.5)

    # 21: Open shaft below (floor missing at dy=+2 AND dy=+3, dx=0)
    put("shaft_below", 0, 2, 0, -2.0)
    put("shaft_below", 0, 3, 0, -2.0)
    b[CV["shaft_below"]] = 1.5

    # 22, 23: Direct wall contact at torso (for wall-jump / wall-kick)
    put("wall_touch_r", 0, 0, 1, 1.5)
    b[CV["wall_touch_r"]] = -0.3
    put("wall_touch_l", 0, 0, -1, 1.5)
    b[CV["wall_touch_l"]] = -0.3

    # 24: Floor hatch / shootable block directly below feet (dy in [+1..+5], dx in [-2..+2])
    for dy in (1, 2, 3, 4, 5):
        for dx in (-2, -1, 0, 1, 2):
            put("door_below", 1, dy, dx, 1.0)

    with torch.no_grad():
        conv.weight.copy_(W)
        conv.bias.copy_(b)


def compile_reactive_weights() -> tuple[DirectWeightReactiveNet, dict[str, Any]]:
    """Construct ``DirectWeightReactiveNet`` with 100% directly-written weights.

    Returns ``(model, metadata)`` where ``metadata`` lists every named neuron in
    every layer for full interpretability and introspection.
    """
    net = DirectWeightReactiveNet()
    _write_spatial_conv_weights(net.spatial_conv)

    # Build unified input name map for Layer 1: [conv(24), scalars(32), h_prev(16)]
    in1_names: list[str] = (
        [f"cv:{n}" for n in CONV_NAMES]
        + [f"sc:{n}" for n in SCALAR_NAMES]
        + [f"hd:{n}" for n in HIDDEN_NAMES]
    )
    in1_map = {name: i for i, name in enumerate(in1_names)}

    # =========================================================================
    # LAYER 1: Predicates & Threshold Detectors (in1_dim=72 -> L1_DIM=96)
    # =========================================================================
    l1 = _LayerBuilder(in1_map, L1_DIM)

    # Navigation intent from BFS corridor compass (dir_x, dir_y)
    # Sharp threshold at ±0.03 (saturates to 1.0 by ±0.065) so vertical shafts
    # with slight horizontal alignment offsets never fall into a dead zone.
    l1.step_gt("want_right", "sc:dir_x", 0.03, gain=30.0)
    l1.step_lt("want_left", "sc:dir_x", -0.03, gain=30.0)
    l1.step_gt("want_right_strong", "sc:dir_x", 0.45, gain=10.0)
    l1.step_lt("want_left_strong", "sc:dir_x", -0.45, gain=10.0)
    l1.step_lt("want_up", "sc:dir_y", -0.18, gain=15.0)
    l1.step_gt("want_down", "sc:dir_y", 0.12, gain=15.0)
    l1.step_lt("goal_above_strong", "sc:dy_goal", -0.18, gain=10.0)
    l1.step_gt("goal_below", "sc:dy_goal", 0.25, gain=10.0)
    # Horizontal alignment band for elevators: |dx_goal| < 0.035 (~4.5px) independent of y!
    l1.step_lt("goal_very_close", "sc:dist_goal", 0.12, gain=25.0)
    l1.step_lt("goal_near", "sc:dist_goal", 0.35, gain=12.0)        # < ~90px
    l1.step_gt("goal_far", "sc:dist_goal", 0.20, gain=12.0)
    l1.step_gt("dx_goal_pos", "sc:dx_goal", 0.035, gain=40.0)
    l1.step_lt("dx_goal_neg", "sc:dx_goal", -0.035, gain=40.0)

    # Pass-through Samus physical states
    for key in (
        "facing_right",
        "facing_left",
        "grounded",
        "rising",
        "falling",
        "morphed",
        "crouched",
        "wall_latched",
        "ordinary",
        "door_trans",
        "has_morph",
        "has_bombs",
        "has_missiles",
        "missile_selected",
        "goal_is_elevator",
        "goal_is_item",
        "goal_is_boss",
        "enemy_present",
        "enemy_close",
        "want_morph_hint",
        "door_needs_missile",
    ):
        l1.step_gt(key, f"sc:{key}", 0.5, gain=10.0)

    # Motion / rest detectors
    l1.step_lt("vx_zero", "sc:vx_abs", 0.08, gain=20.0)
    l1.step_lt("vy_zero", "sc:vy_abs", 0.08, gain=20.0)
    l1.step_gt("moving_fast", "sc:vx_abs", 0.25, gain=10.0)
    l1.add(
        "airborne",
        {"sc:rising": 10.0, "sc:falling": 10.0},
        bias=-4.0,
    )
    # At rest on ground (critical for elevator Down press!)
    l1.add(
        "at_rest_grounded",
        {"sc:grounded": 10.0, "sc:vx_abs": -30.0, "sc:vy_abs": -30.0},
        bias=-5.0,
    )

    # Enemy directional predicates
    l1.step_gt("enemy_right", "sc:enemy_dx", 0.04, gain=12.0)
    l1.step_lt("enemy_left", "sc:enemy_dx", -0.04, gain=12.0)
    l1.step_lt("enemy_above", "sc:enemy_dy", -0.18, gain=10.0)
    l1.step_gt("enemy_below", "sc:enemy_dy", 0.18, gain=10.0)
    # Enemy roughly at Samus's horizontal shot height (|enemy_dy| < 0.28)
    l1.step_lt("enemy_dy_lt_hi", "sc:enemy_dy", 0.28, gain=12.0)
    l1.step_gt("enemy_dy_gt_lo", "sc:enemy_dy", -0.28, gain=12.0)
    # Boss safe-spacing distance (hold ground & rapid-fire; cross-over leap when close!)
    l1.step_lt("enemy_too_close_r", "sc:enemy_dx", 0.45, gain=12.0)
    l1.step_gt("enemy_too_close_l", "sc:enemy_dx", -0.45, gain=12.0)
    l1.step_gt("enemy_far_r", "sc:enemy_dx", 1.15, gain=12.0)
    l1.step_lt("enemy_far_l", "sc:enemy_dx", -1.15, gain=12.0)
    l1.step_gt("boss_cross_r_on", "hd:h_boss_cross_r", 0.12, gain=15.0)
    l1.step_gt("boss_cross_l_on", "hd:h_boss_cross_l", 0.12, gain=15.0)
    l1.add(
        "boss_crossing",
        {"hd:h_boss_cross_r": 12.0, "hd:h_boss_cross_l": 12.0},
        bias=-1.4,
    )
    l1.add(
        "near_left_edge",
        {"cv:wall_l_near": 10.0, "cv:wall_l_far": 10.0, "cv:door_very_close_l": 10.0},
        bias=-3.0,
    )
    l1.add(
        "near_right_edge",
        {"cv:wall_r_near": 10.0, "cv:wall_r_far": 10.0, "cv:door_very_close_r": 10.0},
        bias=-3.0,
    )

    # Spatial receptive field pass-through indicators
    l1.add("wall_r", {"cv:wall_r_near": 10.0, "cv:wall_r_far": 6.0}, bias=-3.0)
    l1.add("wall_l", {"cv:wall_l_near": 10.0, "cv:wall_l_far": 6.0}, bias=-3.0)
    l1.step_gt("wall_r_near", "cv:wall_r_near", 0.4, gain=10.0)
    l1.step_gt("wall_l_near", "cv:wall_l_near", 0.4, gain=10.0)
    l1.step_gt("pit_r", "cv:pit_r", 0.4, gain=10.0)
    l1.step_gt("pit_l", "cv:pit_l", 0.4, gain=10.0)
    l1.step_gt("ceiling_close", "cv:ceiling_close", 0.4, gain=10.0)
    l1.step_gt("morph_gap_r", "cv:morph_gap_r", 0.4, gain=10.0)
    l1.step_gt("morph_gap_l", "cv:morph_gap_l", 0.4, gain=10.0)
    l1.step_gt("morph_ceil_now", "cv:morph_ceil_now", 0.4, gain=10.0)
    l1.step_gt("door_r", "cv:door_r", 0.4, gain=10.0)
    l1.step_gt("door_l", "cv:door_l", 0.4, gain=10.0)
    l1.step_gt("door_close_r", "cv:door_very_close_r", 0.4, gain=10.0)
    l1.step_gt("door_close_l", "cv:door_very_close_l", 0.4, gain=10.0)
    l1.step_gt("door_above", "cv:door_above", 0.4, gain=10.0)
    l1.step_gt("door_below", "cv:door_below", 0.4, gain=10.0)
    l1.step_gt("enemy_grid_r", "cv:enemy_grid_r", 0.4, gain=10.0)
    l1.step_gt("enemy_grid_l", "cv:enemy_grid_l", 0.4, gain=10.0)
    l1.step_gt("enemy_grid_up", "cv:enemy_grid_up", 0.4, gain=10.0)
    l1.step_gt("wall_touch_r", "cv:wall_touch_r", 0.4, gain=10.0)
    l1.step_gt("wall_touch_l", "cv:wall_touch_l", 0.4, gain=10.0)

    # Recurrent oscillator & timer thresholds (reading h_prev!)
    l1.step_gt("osc_shoot_on", "hd:h_shoot_osc", 0.45, gain=20.0)
    l1.step_gt("osc_shoot_reset", "hd:h_shoot_osc", 0.78, gain=20.0)
    l1.step_gt("osc_down_on", "hd:h_down_osc", 0.48, gain=20.0)
    l1.step_gt("osc_down_reset", "hd:h_down_osc", 0.88, gain=20.0)
    l1.step_gt("osc_up_on", "hd:h_up_osc", 0.48, gain=20.0)
    l1.step_gt("osc_up_reset", "hd:h_up_osc", 0.88, gain=20.0)
    l1.step_gt("jump_cd_active", "hd:h_jump_cd", 0.25, gain=15.0)
    l1.step_gt("jump_hold_active", "hd:h_jump_hold", 0.20, gain=15.0)
    l1.step_gt("stuck_trigger", "hd:h_stuck", 0.70, gain=15.0)
    l1.step_gt("unstuck_active", "hd:h_unstuck_timer", 0.10, gain=15.0)
    l1.step_gt("unstuck_early", "hd:h_unstuck_timer", 0.20, gain=15.0)
    l1.step_gt("unstuck_flip_hi", "hd:h_unstuck_flip", 0.50, gain=30.0)
    l1.step_gt("unstuck_flip_reset", "hd:h_unstuck_flip", 0.94, gain=250.0)
    l1.step_gt("select_osc_on", "hd:h_select_osc", 0.82, gain=20.0)
    l1.step_gt("select_osc_reset", "hd:h_select_osc", 0.90, gain=20.0)
    l1.step_gt("boss_jump_pulse", "hd:h_boss_osc", 0.75, gain=20.0)
    l1.step_gt("boss_osc_reset", "hd:h_boss_osc", 0.92, gain=20.0)
    l1.step_gt("gnd_jump_pulse", "hd:h_gnd_jump_osc", 0.35, gain=20.0)
    l1.step_gt("gnd_jump_reset", "hd:h_gnd_jump_osc", 0.85, gain=20.0)
    # Composite L1 gate: horizontally centered on elevator pad (|dx_goal| < 0.035)
    # Uses two bounds? In L1 we check goal_is_elevator AND dist_goal < 0.12;
    # exact horizontal centering (NOT dx_goal_pos AND NOT dx_goal_neg) happens in L2!
    l1.add(
        "elevator_ready",
        {"sc:goal_is_elevator": 10.0, "sc:dist_goal": -40.0},
        bias=-5.0,
    )
    # Composite L1 gate: standing in front of a morph tunnel (need to pause, crouch-shoot, morph)
    l1.add(
        "need_morph_standing",
        {"sc:has_morph": 10.0, "sc:want_morph_hint": 10.0, "sc:morphed": -12.0},
        bias=-15.0,
    )

    # =========================================================================
    # LAYER 2: Tactical Rule Gates (L1_DIM=96 -> L2_DIM=96)
    # =========================================================================
    l2 = _LayerBuilder(l1.out_map, L2_DIM, in_dim=L1_DIM)

    # --- Elevator alignment & activation ---
    # Horizontally centered on elevator pad (|dx| <= 4.5px), independent of y!
    l2.logic_and(
        "elevator_ready",
        pos=("ordinary", "goal_is_elevator", "goal_very_close"),
        neg=("dx_goal_pos", "dx_goal_neg"),
    )
    l2.logic_and(
        "elevator_press_down",
        pos=("ordinary", "goal_is_elevator", "goal_very_close", "at_rest_grounded", "osc_down_on"),
        neg=("morphed", "crouched", "dx_goal_pos", "dx_goal_neg"),
    )
    l2.logic_and(
        "elevator_stand_up",
        pos=("ordinary", "goal_is_elevator", "goal_very_close", "crouched"),
        neg=("dx_goal_pos", "dx_goal_neg"),
    )
    l2.logic_and(
        "elevator_nudge_r",
        pos=("ordinary", "goal_is_elevator", "dx_goal_pos"),
    )
    l2.logic_and(
        "elevator_nudge_l",
        pos=("ordinary", "goal_is_elevator", "dx_goal_neg"),
    )

    # --- Morph Ball tunnel entry / exit ---
    l2.logic_and(
        "need_morph_r",
        pos=("ordinary", "has_morph", "want_right", "morph_gap_r"),
    )
    l2.logic_and(
        "need_morph_l",
        pos=("ordinary", "has_morph", "want_left", "morph_gap_l"),
    )
    l2.logic_and(
        "need_morph_by_hint",
        pos=("ordinary", "has_morph", "want_morph_hint"),
    )
    l2.logic_or(
        "need_morph_any",
        pos=("want_morph_hint", "morph_gap_r", "morph_gap_l"),
        neg=(),
    )
    l2.logic_and(
        "morph_tap_down",
        pos=("ordinary", "has_morph", "grounded", "osc_down_on", "want_morph_hint"),
        neg=("morphed", "goal_is_elevator", "goal_is_boss"),
    )
    l2.logic_and(
        "morph_tap_down_grid_r",
        pos=("ordinary", "has_morph", "grounded", "osc_down_on", "want_right", "morph_gap_r"),
        neg=("morphed", "goal_is_elevator", "goal_is_boss"),
    )
    l2.logic_and(
        "morph_tap_down_grid_l",
        pos=("ordinary", "has_morph", "grounded", "osc_down_on", "want_left", "morph_gap_l"),
        neg=("morphed", "goal_is_elevator", "goal_is_boss"),
    )
    # Unmorph when morphed, no ceiling directly above, and tunnel hint is gone
    l2.logic_and(
        "unmorph_tap_up",
        pos=("ordinary", "morphed", "osc_up_on"),
        neg=("want_morph_hint", "morph_ceil_now", "morph_gap_r", "morph_gap_l"),
    )
    # Also unmorph if stuck as Morph Ball in open air (e.g. blocked by a low shot-block!)
    l2.logic_and(
        "unmorph_when_stuck",
        pos=("ordinary", "morphed", "unstuck_active", "osc_up_on"),
        neg=("morph_ceil_now",),
    )

    # --- Horizontal Navigation (Run & Dash) ---
    l2.logic_and(
        "move_right",
        pos=("ordinary", "want_right"),
        neg=("elevator_ready", "goal_is_boss", "unstuck_early", "need_morph_standing"),
    )
    l2.logic_and(
        "move_left",
        pos=("ordinary", "want_left"),
        neg=("elevator_ready", "goal_is_boss", "unstuck_early", "need_morph_standing"),
    )
    # Hold Dash (B) when running along open corridor (not aligning to elevator, not morphed)
    l2.logic_and(
        "dash_right",
        pos=("ordinary", "want_right_strong", "goal_far"),
        neg=("morphed", "goal_is_elevator", "goal_is_boss", "wall_r_near"),
    )
    l2.logic_and(
        "dash_left",
        pos=("ordinary", "want_left_strong", "goal_far"),
        neg=("morphed", "goal_is_elevator", "goal_is_boss", "wall_l_near"),
    )
    # Hold direction through door transition slightly? No, let ordinary gate keep clean,
    # except walking right into an already-open door!

    # --- Jumping Circuits (Walls, Pits, Vertical Ascent, Wall-Kick, Ascent Hold) ---
    # 1. Jump over wall ahead in travel direction (inhibited during unstuck walk-off)
    l2.logic_and(
        "jump_wall_r",
        pos=("ordinary", "grounded", "want_right", "wall_r", "gnd_jump_pulse"),
        neg=("jump_cd_active", "morphed", "want_morph_hint", "morph_gap_r", "door_close_r", "elevator_ready", "unstuck_early"),
    )
    l2.logic_and(
        "jump_wall_l",
        pos=("ordinary", "grounded", "want_left", "wall_l", "gnd_jump_pulse"),
        neg=("jump_cd_active", "morphed", "want_morph_hint", "morph_gap_l", "door_close_l", "elevator_ready", "unstuck_early"),
    )
    # 2. Jump over pit ahead in travel direction (unless goal wants to drop down!)
    l2.logic_and(
        "jump_pit_r",
        pos=("ordinary", "grounded", "want_right", "pit_r"),
        neg=("jump_cd_active", "want_down", "goal_below", "morphed", "elevator_ready"),
    )
    l2.logic_and(
        "jump_pit_l",
        pos=("ordinary", "grounded", "want_left", "pit_l"),
        neg=("jump_cd_active", "want_down", "goal_below", "morphed", "elevator_ready"),
    )
    # 3. Jump upward when corridor compass points UP (climbing ledges / shafts)
    l2.logic_and(
        "jump_up_climb",
        pos=("ordinary", "grounded", "want_up", "gnd_jump_pulse"),
        neg=("jump_cd_active", "morphed", "ceiling_close", "elevator_ready"),
    )
    # 4. Hold A while rising during jump for full jump arc (unless ceiling overhead or boss short-hop!)
    l2.logic_and(
        "jump_hold_rise",
        pos=("ordinary", "rising"),
        neg=("ceiling_close", "morphed", "goal_is_elevator", "goal_is_boss"),
    )
    l2.logic_and(
        "boss_cross_hold_rise",
        pos=("ordinary", "rising", "goal_is_boss", "boss_crossing"),
        neg=("ceiling_close", "morphed"),
    )
    # 5. Wall-kick when latched to a wall while wanting UP
    l2.logic_and(
        "wall_kick_jump",
        pos=("ordinary", "wall_latched", "want_up"),
    )
    l2.logic_and(
        "wall_kick_push_r",
        pos=("ordinary", "wall_latched", "wall_touch_l", "want_up"),
    )
    l2.logic_and(
        "wall_kick_push_l",
        pos=("ordinary", "wall_latched", "wall_touch_r", "want_up"),
    )

    # --- Shooting Circuits (Doors + Enemies, pulsed by osc_shoot_on!) ---
    # Open doors ahead in travel direction (NOT when target is an item or elevator!)
    l2.logic_and(
        "shoot_door_r",
        pos=("ordinary", "want_right", "door_r", "osc_shoot_on"),
        neg=("morphed", "goal_is_item", "goal_is_elevator"),
    )
    l2.logic_and(
        "shoot_door_l",
        pos=("ordinary", "want_left", "door_l", "osc_shoot_on"),
        neg=("morphed", "goal_is_item", "goal_is_elevator"),
    )
    # Shoot low shot-blocks while crouched before morphing into 1-tile tunnels
    l2.logic_and(
        "shoot_crouch_r",
        pos=("ordinary", "crouched", "door_r", "osc_shoot_on"),
        neg=("morphed", "goal_is_elevator"),
    )
    l2.logic_and(
        "shoot_crouch_l",
        pos=("ordinary", "crouched", "door_l", "osc_shoot_on"),
        neg=("morphed", "goal_is_elevator"),
    )
    # Open floor hatches / shootable floors below feet: jump + aim Down + shoot X!
    l2.logic_and(
        "jump_for_floor_door",
        pos=("ordinary", "grounded", "want_down", "door_below", "gnd_jump_pulse"),
        neg=("jump_cd_active", "morphed", "goal_is_item", "goal_is_elevator", "goal_is_boss"),
    )
    l2.logic_and(
        "aim_down_floor_door",
        pos=("ordinary", "airborne", "want_down", "door_below"),
        neg=("morphed", "goal_is_item", "goal_is_elevator", "goal_is_boss"),
    )
    l2.logic_and(
        "shoot_floor_door",
        pos=("ordinary", "airborne", "want_down", "door_below", "osc_shoot_on"),
        neg=("morphed", "goal_is_item", "goal_is_elevator", "goal_is_boss"),
    )
    # Shoot enemies at horizontal level in front of Samus
    l2.logic_and(
        "shoot_enemy_r",
        pos=("ordinary", "enemy_present", "enemy_right", "enemy_dy_lt_hi", "enemy_dy_gt_lo", "facing_right", "osc_shoot_on"),
        neg=("morphed", "goal_is_elevator"),
    )
    l2.logic_and(
        "shoot_enemy_l",
        pos=("ordinary", "enemy_present", "enemy_left", "enemy_dy_lt_hi", "enemy_dy_gt_lo", "facing_left", "osc_shoot_on"),
        neg=("morphed", "goal_is_elevator"),
    )
    l2.logic_and(
        "shoot_enemy_grid_r",
        pos=("ordinary", "enemy_grid_r", "facing_right", "osc_shoot_on"),
        neg=("morphed",),
    )
    l2.logic_and(
        "shoot_enemy_grid_l",
        pos=("ordinary", "enemy_grid_l", "facing_left", "osc_shoot_on"),
        neg=("morphed",),
    )
    # Aim up & shoot enemies directly overhead
    l2.logic_and(
        "aim_up_enemy",
        pos=("ordinary", "enemy_grid_up"),
        neg=("morphed", "goal_is_elevator"),
    )
    l2.logic_and(
        "shoot_enemy_up",
        pos=("ordinary", "enemy_grid_up", "osc_shoot_on"),
        neg=("morphed", "goal_is_elevator"),
    )
    # Jump over close ground enemy if colliding (not while crouching to morph!)
    l2.logic_and(
        "jump_dodge_enemy",
        pos=("ordinary", "grounded", "enemy_close"),
        neg=("jump_cd_active", "morphed", "goal_is_elevator", "goal_is_boss", "need_morph_standing"),
    )

    # --- Weapon Select (toggle to Missiles when red door or boss needs missiles) ---
    l2.logic_and(
        "select_missile_door",
        pos=("ordinary", "door_needs_missile", "has_missiles", "select_osc_on"),
        neg=("missile_selected",),
    )
    l2.logic_and(
        "select_missile_boss",
        pos=("ordinary", "goal_is_boss", "has_missiles", "select_osc_on"),
        neg=("missile_selected",),
    )

    # --- Boss Combat Circuit (e.g. Bomb Torizo / Ceres Ridley) ---
    # 1. Trigger a full-height cross-over leap AWAY from walls / OVER the boss!
    #    - If near left edge and boss is close (on either side), ALWAYS leap RIGHT.
    #    - If near right edge and boss is close (on either side), ALWAYS leap LEFT.
    #    - In mid-arena, if boss closes in, leap AWAY from the boss into open space!
    l2.logic_and(
        "boss_trigger_cross_r",
        pos=("ordinary", "goal_is_boss", "enemy_present", "near_left_edge", "enemy_too_close_r"),
        neg=("boss_crossing", "morphed", "near_right_edge"),
    )
    l2.logic_and(
        "boss_trigger_cross_l",
        pos=("ordinary", "goal_is_boss", "enemy_present", "near_right_edge", "enemy_too_close_l"),
        neg=("boss_crossing", "morphed", "near_left_edge"),
    )
    l2.logic_and(
        "boss_trigger_close_r",
        pos=("ordinary", "goal_is_boss", "enemy_present", "enemy_left", "enemy_close"),
        neg=("boss_crossing", "morphed", "near_right_edge"),
    )
    l2.logic_and(
        "boss_trigger_close_l",
        pos=("ordinary", "goal_is_boss", "enemy_present", "enemy_right", "enemy_close"),
        neg=("boss_crossing", "morphed", "near_left_edge"),
    )
    l2.logic_and(
        "boss_escape_left_wall",
        pos=("ordinary", "goal_is_boss", "enemy_present", "near_left_edge", "enemy_close"),
        neg=("boss_crossing", "morphed"),
    )
    l2.logic_and(
        "boss_escape_right_wall",
        pos=("ordinary", "goal_is_boss", "enemy_present", "near_right_edge", "enemy_close"),
        neg=("boss_crossing", "morphed"),
    )
    # Active cross-over execution: dash + move across boss + jump on takeoff!
    l2.logic_and(
        "boss_cross_move_r",
        pos=("ordinary", "goal_is_boss", "boss_cross_r_on"),
    )
    l2.logic_and(
        "boss_cross_move_l",
        pos=("ordinary", "goal_is_boss", "boss_cross_l_on"),
    )
    l2.logic_and(
        "boss_cross_jump",
        pos=("ordinary", "goal_is_boss", "boss_crossing", "grounded"),
        neg=("jump_cd_active", "morphed"),
    )
    # 2. Stand-and-fire facing boss at safe range (turn in 1f without turning back to boss!)
    l2.logic_and(
        "boss_turn_right",
        pos=("ordinary", "goal_is_boss", "enemy_present", "enemy_right"),
        neg=("facing_right", "boss_crossing"),
    )
    l2.logic_and(
        "boss_turn_left",
        pos=("ordinary", "goal_is_boss", "enemy_present", "enemy_left"),
        neg=("facing_left", "boss_crossing"),
    )
    # Close distance if boss is across the room (>145px) so shots land & orb drops get grabbed
    l2.logic_and(
        "boss_approach_r",
        pos=("ordinary", "goal_is_boss", "enemy_present", "enemy_far_r"),
        neg=("boss_crossing",),
    )
    l2.logic_and(
        "boss_approach_l",
        pos=("ordinary", "goal_is_boss", "enemy_present", "enemy_far_l"),
        neg=("boss_crossing",),
    )
    # Rapid-fire whenever facing boss (and also while jumping/aiming down!)
    l2.logic_and(
        "boss_shoot_r",
        pos=("ordinary", "goal_is_boss", "enemy_present", "enemy_right", "facing_right", "osc_shoot_on"),
        neg=("morphed",),
    )
    l2.logic_and(
        "boss_shoot_l",
        pos=("ordinary", "goal_is_boss", "enemy_present", "enemy_left", "facing_left", "osc_shoot_on"),
        neg=("morphed",),
    )
    # Diagonal aim up (R) when boss leaps above; diagonal aim down (L) when airborne above boss!
    l2.logic_and(
        "boss_aim_up_diag",
        pos=("ordinary", "goal_is_boss", "enemy_present", "enemy_above"),
        neg=("morphed",),
    )
    l2.logic_and(
        "boss_aim_down_diag",
        pos=("ordinary", "goal_is_boss", "enemy_present", "airborne", "enemy_below"),
        neg=("morphed",),
    )
    # Short rhythmic hop over ground wave attacks (A released on next frame since jump_hold_rise is off!)
    l2.logic_and(
        "boss_dodge_jump",
        pos=("ordinary", "goal_is_boss", "enemy_present", "grounded", "boss_jump_pulse"),
        neg=("jump_cd_active", "morphed", "boss_crossing"),
    )
    # When boss is NOT present (before wake-up or after boss dies), navigate normally toward item/exit!
    l2.logic_and(
        "boss_room_nav_r",
        pos=("ordinary", "goal_is_boss", "want_right"),
        neg=("enemy_present",),
    )
    l2.logic_and(
        "boss_room_nav_l",
        pos=("ordinary", "goal_is_boss", "want_left"),
        neg=("enemy_present",),
    )
    l2.logic_and(
        "boss_room_exit_jump",
        pos=("ordinary", "goal_is_boss", "grounded", "want_up", "gnd_jump_pulse"),
        neg=("enemy_present", "jump_cd_active", "morphed"),
    )
    l2.logic_and(
        "boss_room_exit_hold",
        pos=("ordinary", "goal_is_boss", "rising"),
        neg=("enemy_present", "ceiling_close", "morphed"),
    )

    # --- Unstuck Recovery Circuit ---
    # When stuck_integrator fires -> jump (unless going down) + shoot + horizontal walk-off!
    l2.logic_and(
        "unstuck_jump",
        pos=("ordinary", "unstuck_active", "grounded", "gnd_jump_pulse"),
        neg=("jump_cd_active", "morphed", "goal_is_elevator", "want_down"),
    )
    l2.logic_and(
        "unstuck_shoot",
        pos=("ordinary", "unstuck_active", "osc_shoot_on"),
        neg=("morphed", "goal_is_elevator"),
    )
    l2.logic_and(
        "unstuck_step_r",
        pos=("ordinary", "unstuck_early", "unstuck_flip_hi"),
        neg=("goal_is_elevator",),
    )
    l2.logic_and(
        "unstuck_step_l",
        pos=("ordinary", "unstuck_early"),
        neg=("unstuck_flip_hi", "goal_is_elevator"),
    )
    l2.logic_and(
        "is_currently_stuck",
        pos=("ordinary", "vx_zero", "vy_zero"),
        neg=("goal_is_elevator", "goal_is_boss", "door_trans"),
    )

    # =========================================================================
    # LAYER 3: Motor Head (L2_DIM=96 -> 12 SNES Buttons via Sigmoid)
    # =========================================================================
    motor = _LayerBuilder(l2.out_map, N_BUTTONS, in_dim=L2_DIM)
    # Initialize all 12 buttons with negative baseline bias (-3.0 -> sigmoid(-3)=0.047 OFF)
    # Any active Layer-2 rule gate (+6.0) flips logit to +3.0 -> sigmoid(+3)=0.953 ON!
    motor.W.zero_()
    motor.b.fill_(-3.0)

    def wire_btn(btn_name: str, rules: dict[str, float]) -> None:
        bi = BTN[btn_name]
        for rname, weight in rules.items():
            motor.W[bi, l2.out_map[rname]] += float(weight)

    wire_btn("Right", {
        "move_right": 6.0,
        "elevator_nudge_r": 6.0,
        "wall_kick_push_r": 12.0,
        "wall_kick_push_l": -12.0,
        "boss_turn_right": 6.0,
        "boss_approach_r": 6.0,
        "boss_cross_move_r": 10.0,
        "boss_cross_move_l": -10.0,
        "boss_room_nav_r": 6.0,
        "unstuck_step_r": 6.0,
        "unstuck_step_l": -6.0,
        "elevator_ready": -10.0,
    })
    wire_btn("Left", {
        "move_left": 6.0,
        "elevator_nudge_l": 6.0,
        "wall_kick_push_l": 12.0,
        "wall_kick_push_r": -12.0,
        "boss_turn_left": 6.0,
        "boss_approach_l": 6.0,
        "boss_cross_move_l": 10.0,
        "boss_cross_move_r": -10.0,
        "boss_room_nav_l": 6.0,
        "unstuck_step_l": 6.0,
        "unstuck_step_r": -6.0,
        "elevator_ready": -10.0,
    })
    wire_btn("B", {  # Dash
        "dash_right": 6.0,
        "dash_left": 6.0,
        "boss_cross_move_r": 6.0,
        "boss_cross_move_l": 6.0,
        "elevator_ready": -10.0,
    })
    wire_btn("A", {  # Jump
        "jump_wall_r": 6.0,
        "jump_wall_l": 6.0,
        "jump_pit_r": 6.0,
        "jump_pit_l": 6.0,
        "jump_up_climb": 6.0,
        "jump_hold_rise": 6.0,
        "boss_cross_hold_rise": 6.0,
        "wall_kick_jump": 8.0,
        "jump_dodge_enemy": 6.0,
        "boss_dodge_jump": 6.0,
        "boss_cross_jump": 8.0,
        "boss_room_exit_jump": 6.0,
        "boss_room_exit_hold": 6.0,
        "unstuck_jump": 6.0,
        "jump_for_floor_door": 6.0,
        "elevator_ready": -12.0,
    })
    wire_btn("X", {  # Shoot / Bomb
        "shoot_door_r": 6.0,
        "shoot_door_l": 6.0,
        "shoot_crouch_r": 6.0,
        "shoot_crouch_l": 6.0,
        "shoot_floor_door": 6.0,
        "shoot_enemy_r": 6.0,
        "shoot_enemy_l": 6.0,
        "shoot_enemy_grid_r": 6.0,
        "shoot_enemy_grid_l": 6.0,
        "shoot_enemy_up": 6.0,
        "boss_shoot_r": 6.0,
        "boss_shoot_l": 6.0,
        "unstuck_shoot": 6.0,
    })
    wire_btn("Up", {  # Aim Up / Unmorph / Stand up on elevator
        "unmorph_tap_up": 6.0,
        "unmorph_when_stuck": 6.0,
        "aim_up_enemy": 6.0,
        "elevator_stand_up": 8.0,
    })
    wire_btn("Down", {  # Crouch / Morph / Elevator Down / Aim Down
        "elevator_press_down": 8.0,
        "morph_tap_down": 6.0,
        "morph_tap_down_grid_r": 6.0,
        "morph_tap_down_grid_l": 6.0,
        "aim_down_floor_door": 6.0,
    })
    wire_btn("L", {  # Aim Diagonal Down (shoot boss/orbs while airborne!)
        "boss_aim_down_diag": 6.0,
    })
    wire_btn("R", {  # Aim Diagonal Up (shoot leaping boss!)
        "boss_aim_up_diag": 6.0,
    })
    wire_btn("Select", {
        "select_missile_door": 6.0,
        "select_missile_boss": 6.0,
    })

    # =========================================================================
    # RNN TRANSITION HEAD: [in1(72), l1(96), l2(96)] -> h_next(16)
    # =========================================================================
    rnn_in_names: list[str] = (
        in1_names
        + [f"l1:{name}" for name in _ordered_names(l1.out_map, L1_DIM)]
        + [f"l2:{name}" for name in _ordered_names(l2.out_map, L2_DIM)]
    )
    rnn_in_map = {name: i for i, name in enumerate(rnn_in_names)}
    rnn = _LayerBuilder(rnn_in_map, HIDDEN_STATE_DIM)

    # 0: h_shoot_osc — Period-5 sawtooth (+0.22/frame, reset by -1.2 when >0.78)
    rnn.add(
        "h_shoot_osc",
        {"hd:h_shoot_osc": 1.0, "l1:osc_shoot_reset": -1.2},
        bias=0.22,
    )
    # 1: h_down_osc — Period-10 morph double-tap Down sawtooth
    rnn.add(
        "h_down_osc",
        {"hd:h_down_osc": 1.0, "l1:osc_down_reset": -1.2},
        bias=0.11,
    )
    # 2: h_up_osc — Period-10 unmorph double-tap Up sawtooth
    rnn.add(
        "h_up_osc",
        {"hd:h_up_osc": 1.0, "l1:osc_up_reset": -1.2},
        bias=0.11,
    )
    # 3: h_jump_cd — Charges to 1.0 while airborne, decays -0.40/frame on ground
    #    (forces clean 2-frame A release upon landing so Samus re-jumps!)
    rnn.add(
        "h_jump_cd",
        {"hd:h_jump_cd": 1.0, "l1:airborne": 1.2, "l1:grounded": -0.42},
        bias=0.0,
    )
    # 4: h_jump_hold — Active while rising, clears on ground
    rnn.add(
        "h_jump_hold",
        {"l1:rising": 1.0, "l1:grounded": -1.0},
        bias=0.0,
    )
    # 5: h_stuck — Integrates stuckness (+0.025/f), decays fast when moving (-0.20/f),
    #    resets when unstuck maneuver triggers!
    rnn.add(
        "h_stuck",
        {
            "hd:h_stuck": 1.0,
            "l2:is_currently_stuck": 0.028,
            "l1:moving_fast": -0.25,
            "l1:door_trans": -1.0,
            "l1:unstuck_active": -0.5,
        },
        bias=-0.005,
    )
    # 6: h_unstuck_timer — Jumps to 1.0 on stuck_trigger, counts down -0.02/frame (~50f)
    rnn.add(
        "h_unstuck_timer",
        {
            "hd:h_unstuck_timer": 1.0,
            "l1:stuck_trigger": 1.0,
            "l1:door_trans": -1.0,
        },
        bias=-0.02,
    )
    # 7: h_unstuck_flip — Period-160 alternating left/right unstuck sawtooth
    #    (80f Left, 80f Right so each 50f unstuck maneuver commits cleanly to one side)
    rnn.add(
        "h_unstuck_flip",
        {
            "hd:h_unstuck_flip": 1.0,
            "l1:unstuck_flip_reset": -1.2,
        },
        bias=0.006,
    )
    # 8: h_select_osc — Period-14 weapon-select toggle sawtooth
    rnn.add(
        "h_select_osc",
        {"hd:h_select_osc": 1.0, "l1:select_osc_reset": -1.2},
        bias=0.075,
    )
    # 9: h_boss_osc — Period-30 boss dodge jump rhythm
    rnn.add(
        "h_boss_osc",
        {"hd:h_boss_osc": 1.0, "l1:boss_osc_reset": -1.2},
        bias=0.035,
    )
    # 10: h_prev_a — Track jump state
    rnn.add("h_prev_a", {"l1:rising": 1.0}, bias=0.0)
    # 11: h_gnd_jump_osc — Period-8 grounded jump re-tap oscillator
    #     (ensures A is pulsed cleanly if a jump gets blocked on a micro-ledge)
    rnn.add(
        "h_gnd_jump_osc",
        {"hd:h_gnd_jump_osc": 1.0, "l1:gnd_jump_reset": -1.2},
        bias=0.14,
    )
    # 12: h_boss_cross_r — Latches to 1.0 when cornered left or boss too close on right;
    #     decays over ~32 frames (-0.031/f) so Samus leaps cleanly OVER the boss!
    rnn.add(
        "h_boss_cross_r",
        {
            "hd:h_boss_cross_r": 1.0,
            "l2:boss_trigger_cross_r": 1.2,
            "l2:boss_trigger_close_r": 1.2,
            "l2:boss_escape_left_wall": 1.2,
            "l1:door_trans": -1.0,
        },
        bias=-0.031,
    )
    # 13: h_boss_cross_l — Symmetric cross-over leap left latch (~32 frames)
    rnn.add(
        "h_boss_cross_l",
        {
            "hd:h_boss_cross_l": 1.0,
            "l2:boss_trigger_cross_l": 1.2,
            "l2:boss_trigger_close_l": 1.2,
            "l2:boss_escape_right_wall": 1.2,
            "l1:door_trans": -1.0,
        },
        bias=-0.031,
    )

    # Copy all compiled weights directly into PyTorch parameters (NO gradient descent!)
    with torch.no_grad():
        net.layer1.weight.copy_(l1.W)
        net.layer1.bias.copy_(l1.b)
        net.layer2.weight.copy_(l2.W)
        net.layer2.bias.copy_(l2.b)
        net.motor_head.weight.copy_(motor.W)
        net.motor_head.bias.copy_(motor.b)
        net.rnn_head.weight.copy_(rnn.W)
        net.rnn_head.bias.copy_(rnn.b)

    total_params = sum(p.numel() for p in net.parameters())
    nonzero_params = sum(int((p != 0).sum().item()) for p in net.parameters())
    metadata = {
        "architecture": "DirectWeightReactiveNet",
        "training_steps": 0,
        "backprop_used": False,
        "total_parameters": total_params,
        "nonzero_parameters": nonzero_params,
        "sparsity": round(1.0 - nonzero_params / max(1, total_params), 4),
        "conv_filters": list(CONV_NAMES),
        "scalar_inputs": list(SCALAR_NAMES),
        "hidden_state": list(HIDDEN_NAMES),
        "layer1_neurons": dict(l1.out_map),
        "layer2_neurons": dict(l2.out_map),
        "buttons": list(SNES12_NAMES),
    }
    return net, metadata


def _ordered_names(name_to_idx: dict[str, int], total: int) -> list[str]:
    out = [f"unused_{i}" for i in range(total)]
    for name, idx in name_to_idx.items():
        out[idx] = name
    return out


def save_reactive_weights(path: Path | str) -> dict[str, Any]:
    """Compile and save ``DirectWeightReactiveNet`` weights directly to disk."""
    net, meta = compile_reactive_weights()
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": net.state_dict(), "metadata": meta}, out_path)
    return meta


def load_reactive_weights(path: Path | str) -> tuple[DirectWeightReactiveNet, dict[str, Any]]:
    """Load saved weights into a fresh ``DirectWeightReactiveNet``."""
    payload = torch.load(Path(path), map_location="cpu", weights_only=False)
    net = DirectWeightReactiveNet()
    net.load_state_dict(payload["state_dict"])
    net.eval()
    return net, payload["metadata"]
