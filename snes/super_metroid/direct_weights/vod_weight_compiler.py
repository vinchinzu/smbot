"""Direct-weight visual Modern Hopfield / Attention network compiled from YouTube VODs.

ZERO gradient descent, ZERO backpropagation, ZERO RAM reads at play time!

How the weights are written directly from ShinyZeni's 40:xx speedrun VODs
-------------------------------------------------------------------------
1. **Visual Feature ConvNet** (``AvgPool2d`` + hand-authored ``Conv2d``):
   - Crops the 256×224 SNES playfield (``y in [32..224]``, ignoring the HUD).
   - ``AvgPool2d(8, 8)`` -> ``(3, 24, 32)`` suppresses YouTube H.264 chroma
     subsampling and 1–2px capture-box jitter.
   - Hand-authored 3×3 ``Conv2d`` filters (Rec.601 luminance, Sobel-X, Sobel-Y,
     Red-Green color opponent, Blue-Yellow color opponent) + 1×1 luminance
     temporal motion filter on ``frame_t - frame_{t-3}``.
   - L2-normalized descriptor ``z ∈ R^4608`` cancels YouTube brightness/gamma
     differences relative to live ``stable-retro`` RGB frames.

2. **Direct-Weight Modern Hopfield / Cross-Attention Layer**:
   Given ``M`` VOD demonstration pairs ``(z_i, u_i)`` extracted directly from
   the ShinyZeni MP4 videos (256×224 calibrated ``game_box`` + green-fill SNES
   controller schematic at ``(1650, 724)``):
   - ``key_proj.weight = beta * Z``  (shape ``(M, 4608)``)
   - ``key_proj.bias   = -0.5 * beta * ||Z||^2``  (exact Gaussian RBF attention!)
   - ``val_proj.weight = gamma * U^T``  (shape ``(12, M)``)
   - ``val_proj.bias   = -0.5 * gamma``
   At inference time, ``forward(frame_rgb, prev_rgb)`` runs pure tensor ops
   (ZERO ``if`` statements, ZERO RAM reads!) and outputs 12 SNES button
   probabilities directly from raw emulator pixels.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from super_metroid.direct_weights.circuit_compiler import N_BUTTONS, SNES12_NAMES
from super_metroid.paths import GAME_DIR

YT_REF_DIR = GAME_DIR / "refs" / "yt_reference"
SNES_W = 256
SNES_H = 224
HUD_H = 32
PLAY_H = SNES_H - HUD_H  # 192
GRID_H = PLAY_H // 8     # 24
GRID_W = SNES_W // 8     # 32
VISUAL_FEAT_DIM = 6 * GRID_H * GRID_W  # 4608


def _write_analytical_visual_filters(
    edge_conv: nn.Conv2d, motion_conv: nn.Conv2d
) -> None:
    """Hand-write analytical luminance, Sobel-X/Y, color-opponent & motion kernels."""
    # edge_conv: (5, 3, 3, 3)
    w = torch.zeros((5, 3, 3, 3), dtype=torch.float32)
    luma = torch.tensor([0.299, 0.587, 0.114], dtype=torch.float32)

    # Filter 0: Smooth luminance (centered Gaussian-ish 3x3)
    gauss = torch.tensor([[1.0, 2.0, 1.0], [2.0, 4.0, 2.0], [1.0, 2.0, 1.0]]) / 16.0
    for c in range(3):
        w[0, c] = luma[c] * gauss * 0.65

    # Filter 1: Sobel-X edge detector on luminance (invariant to brightness/gamma)
    sobel_x = torch.tensor([[-1.0, 0.0, 1.0], [-2.0, 0.0, 2.0], [-1.0, 0.0, 1.0]]) / 4.0
    for c in range(3):
        w[1, c] = luma[c] * sobel_x * 1.4

    # Filter 2: Sobel-Y edge detector on luminance
    sobel_y = sobel_x.t()
    for c in range(3):
        w[2, c] = luma[c] * sobel_y * 1.4

    # Filter 3: Red-Green opponent (highlights Samus orange/red suit + red doors)
    w[3, 0, 1, 1] = 0.85
    w[3, 1, 1, 1] = -0.85

    # Filter 4: Blue-Yellow opponent (highlights blue doors + metallic rooms)
    w[4, 2, 1, 1] = 0.85
    w[4, 0, 1, 1] = -0.425
    w[4, 1, 1, 1] = -0.425

    # motion_conv: (1, 3, 1, 1) luminance temporal difference
    mw = torch.zeros((1, 3, 1, 1), dtype=torch.float32)
    for c in range(3):
        mw[0, c, 0, 0] = luma[c] * 0.9

    with torch.no_grad():
        edge_conv.weight.copy_(w)
        motion_conv.weight.copy_(mw)


class VodHopfieldVisualNet(nn.Module):
    """Pure pixel-input Conv2d + Modern Hopfield/Attention network (zero backprop).

    ZERO Python ``if``/``else``/``for`` inside ``forward()``.
    Takes ONLY raw 256×224 RGB emulator frames (no RAM, no collision maps).
    """

    def __init__(self, num_memories: int) -> None:
        super().__init__()
        self.num_memories = int(num_memories)
        self.pool = nn.AvgPool2d(kernel_size=8, stride=8)
        self.edge_conv = nn.Conv2d(3, 5, kernel_size=3, padding=1, bias=False)
        self.motion_conv = nn.Conv2d(3, 1, kernel_size=1, padding=0, bias=False)
        self.key_proj = nn.Linear(VISUAL_FEAT_DIM, self.num_memories, bias=True)
        self.val_proj = nn.Linear(self.num_memories, N_BUTTONS, bias=True)
        _write_analytical_visual_filters(self.edge_conv, self.motion_conv)

    def encode_pixels(
        self, frame_rgb: torch.Tensor, prev_rgb: torch.Tensor
    ) -> torch.Tensor:
        """Pure Conv2d + AvgPool2d + L2-normalize visual feature descriptor."""
        cur = self.pool(frame_rgb[:, :, HUD_H:SNES_H, :])
        prv = self.pool(prev_rgb[:, :, HUD_H:SNES_H, :])
        spatial = self.edge_conv(cur)
        motion = self.motion_conv(cur - prv)
        feat = torch.cat((spatial, motion), dim=1).flatten(1)
        return F.normalize(feat, p=2.0, dim=-1)

    def forward(
        self, frame_rgb: torch.Tensor, prev_rgb: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Pure forward pass: raw RGB pixels -> ``(button_probs [B,12], attn [B,M])``."""
        z = self.encode_pixels(frame_rgb, prev_rgb)
        attn = F.softmax(self.key_proj(z), dim=-1)
        probs = torch.sigmoid(self.val_proj(attn))
        return probs, attn


# ---------------------------------------------------------------------------
# VOD Decoding + Green-Fill Controller Schematic Extraction
# ---------------------------------------------------------------------------


def _load_vod_meta(vod_id: str) -> tuple[Path, list[int], float, dict[str, Any]]:
    """Return ``(video_path, game_box_xywh, fps, layout_dict)`` for a reference VOD."""
    vod_dir = YT_REF_DIR / vod_id
    layout = json.loads((vod_dir / "layout.json").read_text(encoding="utf-8"))
    manifest_path = vod_dir / "vod_manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        video_path = vod_dir / manifest["video_rel"]
        game_box = [int(v) for v in manifest["game_box"]]
        fps = float(manifest.get("fps", layout.get("fps", 60.0)))
    else:
        video_path = vod_dir / "video" / f"{vod_id}.mp4"
        if vod_id == "dbDYK6db_uo":
            game_box = [326, 32, 1271, 978]
        else:
            regions = layout["regions"]
            box_obj = regions.get("game_monitor") or regions.get("game_viewport")
            game_box = [int(v) for v in box_obj["box"]]
        fps = float(layout.get("fps", 60.0))
    return video_path, game_box, fps, layout


def decode_vod_game_clip(
    vod_id: str,
    start_s: float,
    duration_s: float,
) -> np.ndarray:
    """Decode calibrated 256×224 RGB frames from a ShinyZeni VOD via ffmpeg."""
    video_path, (gx, gy, gw, gh), _fps, _layout = _load_vod_meta(vod_id)
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-ss",
        f"{start_s:.4f}",
        "-i",
        str(video_path),
        "-t",
        f"{duration_s:.4f}",
        "-vf",
        f"crop={gw}:{gh}:{gx}:{gy},scale={SNES_W}:{SNES_H}:flags=area",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    raw = subprocess.check_output(cmd)
    frame_bytes = SNES_W * SNES_H * 3
    n = len(raw) // frame_bytes
    return np.frombuffer(raw[: n * frame_bytes], dtype=np.uint8).reshape(
        n, SNES_H, SNES_W, 3
    ).copy()


def extract_vod_schematic_buttons(
    vod_id: str,
    start_s: float,
    duration_s: float,
) -> np.ndarray:
    """Extract 12-button SNES-vanilla presses from the green-fill schematic at (1650, 724)."""
    video_path, _gbox, _fps, layout = _load_vod_meta(vod_id)
    cx, cy, cw, ch = [int(v) for v in layout["regions"]["controller_schematic"]["box"]]
    order: list[str] = layout["buttons"]["order"]
    harness_order: list[str] = layout["buttons"]["retro_harness_order"]
    boxes_xyxy: dict[str, list[int]] = layout["buttons"]["schematic_boxes_xyxy"]
    thresh = float(layout["buttons"]["green_excess_top5_threshold"])
    r2v: dict[str, str] = layout["buttons"]["runner_to_vanilla_map"]

    slices = [
        (boxes_xyxy[name][1] - cy, boxes_xyxy[name][3] - cy, boxes_xyxy[name][0] - cx, boxes_xyxy[name][2] - cx)
        for name in order
    ]
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-ss",
        f"{start_s:.4f}",
        "-i",
        str(video_path),
        "-t",
        f"{duration_s:.4f}",
        "-vf",
        f"crop={cw}:{ch}:{cx}:{cy}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-",
    ]
    raw = subprocess.check_output(cmd)
    frame_bytes = cw * ch * 3
    n = len(raw) // frame_bytes
    arr = np.frombuffer(raw[: n * frame_bytes], dtype=np.uint8).reshape(n, ch, cw, 3)
    g_ex = arr[:, :, :, 1].astype(np.int16) - np.maximum(
        arr[:, :, :, 0], arr[:, :, :, 2]
    ).astype(np.int16)

    scores = np.empty((n, len(order)), dtype=np.float32)
    for bi, (ly1, ly2, lx1, lx2) in enumerate(slices):
        sub = g_ex[:, ly1:ly2, lx1:lx2].reshape(n, -1)
        k = min(5, sub.shape[1])
        scores[:, bi] = np.partition(sub, -k, axis=1)[:, -k:].mean(axis=1)

    raw_btns = (scores >= thresh).astype(np.uint8)
    h_idx = {name: i for i, name in enumerate(harness_order)}
    harness_btns = np.zeros((n, N_BUTTONS), dtype=np.uint8)
    for bi, raw_name in enumerate(order):
        van_name = r2v[raw_name]
        harness_btns[:, h_idx[van_name]] |= raw_btns[:, bi]
    return harness_btns


@dataclass(frozen=True)
class VodSegmentSpec:
    """One video segment to compile directly into Hopfield Key/Value weights."""

    vod_id: str
    start_s: float
    duration_s: float
    button_lag_frames: int = 0
    label: str = ""


def compile_vod_hopfield_weights(
    segments: Sequence[VodSegmentSpec],
    *,
    beta: float = 45.0,
    gamma: float = 12.0,
    stride: int = 1,
    motion_gap: int = 3,
    extra_emu_pairs: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None,
) -> tuple[VodHopfieldVisualNet, dict[str, Any]]:
    """Directly compile ShinyZeni VOD frames + schematic buttons into Hopfield weights.

    No gradient descent, no optimizer, no training loop. Every row of ``key_proj``
    and column of ``val_proj`` is written analytically in one pass.
    """
    # Temporary encoder with analytical Sobel/color/motion filters
    encoder = VodHopfieldVisualNet(num_memories=1)
    encoder.eval()

    all_keys: list[torch.Tensor] = []
    all_vals: list[torch.Tensor] = []
    seg_stats: list[dict[str, Any]] = []

    with torch.no_grad():
        for seg in segments:
            frames = decode_vod_game_clip(seg.vod_id, seg.start_s, seg.duration_s)
            btns = extract_vod_schematic_buttons(seg.vod_id, seg.start_s, seg.duration_s)
            n = min(len(frames), len(btns))
            if n <= motion_gap + abs(seg.button_lag_frames):
                continue
            frames = frames[:n]
            btns = btns[:n]

            # Shift button stream to compensate for capture-card input-overlay lag
            if seg.button_lag_frames != 0:
                shifted = np.zeros_like(btns)
                lag = int(seg.button_lag_frames)
                if lag > 0:
                    shifted[:-lag] = btns[lag:]
                else:
                    shifted[-lag:] = btns[:lag]
                btns = shifted

            idxs = np.arange(motion_gap, n, max(1, int(stride)))
            cur_t = torch.from_numpy(frames[idxs]).permute(0, 3, 1, 2).float() / 255.0
            prv_t = torch.from_numpy(frames[idxs - motion_gap]).permute(0, 3, 1, 2).float() / 255.0
            z = encoder.encode_pixels(cur_t, prv_t)
            u = torch.from_numpy(btns[idxs].astype(np.float32))
            all_keys.append(z)
            all_vals.append(u)
            seg_stats.append(
                {
                    "vod_id": seg.vod_id,
                    "label": seg.label,
                    "start_s": seg.start_s,
                    "duration_s": seg.duration_s,
                    "button_lag_frames": seg.button_lag_frames,
                    "memories_compiled": int(len(idxs)),
                    "active_button_frac": round(float((u.sum(dim=1) > 0).float().mean()), 3),
                }
            )

        if extra_emu_pairs is not None:
            cur_e, prv_e, btn_e = extra_emu_pairs
            cur_t = torch.from_numpy(cur_e).permute(0, 3, 1, 2).float() / 255.0
            prv_t = torch.from_numpy(prv_e).permute(0, 3, 1, 2).float() / 255.0
            z = encoder.encode_pixels(cur_t, prv_t)
            u = torch.from_numpy(btn_e.astype(np.float32))
            all_keys.append(z)
            all_vals.append(u)

    Z = torch.cat(all_keys, dim=0)  # (M, 4608)
    U = torch.cat(all_vals, dim=0)  # (M, 12)
    M = int(Z.shape[0])

    net = VodHopfieldVisualNet(num_memories=M)
    with torch.no_grad():
        # Exact RBF / Modern Hopfield attention weights:
        #   score_i(z) = beta * (k_i . z) - 0.5 * beta * ||k_i||^2
        net.key_proj.weight.copy_(beta * Z)
        net.key_proj.bias.copy_(-0.5 * beta * (Z * Z).sum(dim=-1))
        # Direct button readout: sigmoid(gamma * (attn @ U - 0.5))
        net.val_proj.weight.copy_(gamma * U.t())
        net.val_proj.bias.fill_(-0.5 * gamma)

    net.eval()
    total_params = sum(p.numel() for p in net.parameters())
    meta = {
        "architecture": "VodHopfieldVisualNet",
        "training_steps": 0,
        "backprop_used": False,
        "uses_ram_at_inference": False,
        "input_modality": "raw_256x224_rgb_pixels_only",
        "num_memories": M,
        "feature_dim": VISUAL_FEAT_DIM,
        "beta": beta,
        "gamma": gamma,
        "total_parameters": total_params,
        "segments": seg_stats,
        "buttons": list(SNES12_NAMES),
    }
    return net, meta


def save_vod_hopfield_weights(
    path: Path | str,
    net: VodHopfieldVisualNet,
    metadata: dict[str, Any],
) -> None:
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "num_memories": net.num_memories,
            "state_dict": net.state_dict(),
            "metadata": metadata,
        },
        out_path,
    )


def load_vod_hopfield_weights(
    path: Path | str,
) -> tuple[VodHopfieldVisualNet, dict[str, Any]]:
    payload = torch.load(Path(path), map_location="cpu", weights_only=False)
    net = VodHopfieldVisualNet(num_memories=int(payload["num_memories"]))
    net.load_state_dict(payload["state_dict"])
    net.eval()
    return net, payload["metadata"]
