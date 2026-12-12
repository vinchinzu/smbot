"""Directly-authored (zero-backprop) neural networks that play Super Metroid.

Contains two complementary direct-weight architectures:
  1. ``DirectWeightReactiveNet`` (``circuit_compiler.py``):
     A pure PyTorch Conv2d + MLP + RNN whose every weight and bias is compiled
     analytically by hand (ReLU logic gates, spatial receptive fields, and
     recurrent neural oscillators — zero training, zero Python ``if`` in
     ``forward()``).
  2. ``VodHopfieldVisualNet`` (``vod_weight_compiler.py``):
     A pure pixel-input Conv2d + Modern Hopfield / Cross-Attention network whose
     Key and Value weight matrices are written directly from ShinyZeni 40:xx
     speedrun VODs (calibrated 256x224 frames + green-fill controller schematic
     buttons — zero backprop, zero RAM reads at inference).
"""

from super_metroid.direct_weights.circuit_compiler import (
    GRID_CHANNELS,
    GRID_SIZE,
    HIDDEN_STATE_DIM,
    N_BUTTONS,
    SCALAR_DIM,
    SNES12_NAMES,
    DirectWeightReactiveNet,
    compile_reactive_weights,
)

__all__ = [
    "DirectWeightReactiveNet",
    "GRID_CHANNELS",
    "GRID_SIZE",
    "HIDDEN_STATE_DIM",
    "N_BUTTONS",
    "SCALAR_DIM",
    "SNES12_NAMES",
    "compile_reactive_weights",
]
