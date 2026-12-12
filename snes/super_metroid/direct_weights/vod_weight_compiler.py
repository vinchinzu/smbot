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
CTX_GRID_H = GRID_H // 4  # 6
CTX_GRID_W = GRID_W // 4  # 8
CTX_FEAT_DIM = 6 * CTX_GRID_H * CTX_GRID_W  # 288
RECURRENT_FEAT_DIM = VISUAL_FEAT_DIM + CTX_FEAT_DIM  # 4896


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


class RecurrentVodHopfieldNet(nn.Module):
    """Pure pixel-input Recurrent Visual-Context Modern Hopfield network (zero backprop).

    Extends ``VodHopfieldVisualNet`` with a pure-tensor exponential moving average
    visual trajectory trace ``h_t ∈ R^288`` (6×8 coarse spatial+motion summary):
      - ``h_next = (1 - alpha) * h_prev + alpha * coarse(frame_t, frame_{t-3})``
      - ``q_t = normalize([z_t, ctx_weight * normalize(h_next)]) ∈ R^4896``
    This allows ONE unified raw-pixel network to disambiguate backtracking and
    bidirectional rooms (e.g. Ceres Outbound L→R AND Ceres Escape R→L, or Morph
    Ball grab + return) and resist single-frame lightning/explosion flashes —
    with ZERO Python control flow in ``forward()`` and ZERO RAM reads!
    """

    def __init__(
        self,
        num_memories: int,
        *,
        ctx_alpha: float = 0.06,
        ctx_weight: float = 0.45,
    ) -> None:
        super().__init__()
        self.num_memories = int(num_memories)
        self.register_buffer("ctx_alpha", torch.tensor(float(ctx_alpha), dtype=torch.float32))
        self.register_buffer("ctx_weight", torch.tensor(float(ctx_weight), dtype=torch.float32))
        self.pool = nn.AvgPool2d(kernel_size=8, stride=8)
        self.ctx_pool = nn.AvgPool2d(kernel_size=4, stride=4)
        self.edge_conv = nn.Conv2d(3, 5, kernel_size=3, padding=1, bias=False)
        self.motion_conv = nn.Conv2d(3, 1, kernel_size=1, padding=0, bias=False)
        self.key_proj = nn.Linear(RECURRENT_FEAT_DIM, self.num_memories, bias=True)
        self.val_proj = nn.Linear(self.num_memories, N_BUTTONS, bias=True)
        _write_analytical_visual_filters(self.edge_conv, self.motion_conv)

    def init_context(self, batch_size: int = 1, device: torch.device | None = None) -> torch.Tensor:
        return torch.zeros((batch_size, CTX_FEAT_DIM), dtype=torch.float32, device=device)

    def encode_frame_and_coarse(
        self, frame_rgb: torch.Tensor, prev_rgb: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Pure Conv2d + AvgPool2d visual descriptor + coarse 288-dim context."""
        cur = self.pool(frame_rgb[:, :, HUD_H:SNES_H, :])
        prv = self.pool(prev_rgb[:, :, HUD_H:SNES_H, :])
        spatial = self.edge_conv(cur)
        motion = self.motion_conv(cur - prv)
        fmap = torch.cat((spatial, motion), dim=1)
        z_now = F.normalize(fmap.flatten(1), p=2.0, dim=-1)
        c_now = F.normalize(self.ctx_pool(fmap).flatten(1), p=2.0, dim=-1)
        return z_now, c_now

    def forward(
        self,
        frame_rgb: torch.Tensor,
        prev_rgb: torch.Tensor,
        h_prev: torch.Tensor,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Pure forward pass: ``(frame_rgb, prev_rgb, h_prev) -> (probs, attn, h_next)``."""
        z_now, c_now = self.encode_frame_and_coarse(frame_rgb, prev_rgb)
        h_next = (1.0 - self.ctx_alpha) * h_prev + self.ctx_alpha * c_now
        c_unit = F.normalize(h_next, p=2.0, dim=-1)
        q = F.normalize(torch.cat((z_now, self.ctx_weight * c_unit), dim=-1), p=2.0, dim=-1)
        attn = F.softmax(self.key_proj(q), dim=-1)
        probs = torch.sigmoid(self.val_proj(attn))
        return probs, attn, h_next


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
    min_active_button_frac: float = 0.25,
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
            active_frac = float((u.sum(dim=1) > 0).float().mean())
            if active_frac < min_active_button_frac:
                continue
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
                    "active_button_frac": round(active_frac, 3),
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


def compress_hopfield_memories(
    Z: torch.Tensor,
    U: torch.Tensor,
    *,
    sim_threshold: float = 0.985,
    max_btn_l1: float = 0.0,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Fast analytical coreset compression (zero backprop!).

    Groups frames by exact discrete SNES-12 button chord (when ``max_btn_l1 == 0``)
    so brief 1-2 frame Shoot/Jump taps are NEVER diluted below 0.5, then uses
    batched matrix multiplication to merge near-duplicate visual descriptors
    (cosine >= ``sim_threshold``) across VODs into denoised prototypes.
    """
    n = int(Z.shape[0])
    if n == 0:
        return Z, U, torch.zeros((0,), dtype=torch.float32)

    Z_cpu = Z.detach().cpu().float()
    U_cpu = U.detach().cpu().float()

    # Exact-chord bucketed greedy coreset: O(N) vectorized within each chord!
    if max_btn_l1 <= 0.0:
        bits = (U_cpu > 0.5).to(torch.int32).numpy()
        powers = (1 << np.arange(bits.shape[1], dtype=np.int32))
        chord_ids = bits @ powers
        out_z: list[torch.Tensor] = []
        out_u: list[torch.Tensor] = []
        out_c: list[torch.Tensor] = []

        for cid in np.unique(chord_ids):
            idxs = np.nonzero(chord_ids == cid)[0]
            zc = Z_cpu[idxs]  # (K, D)
            uc = U_cpu[idxs[0]]  # exact shared chord (12,)
            K = int(zc.shape[0])
            if K == 1:
                out_z.append(zc)
                out_u.append(uc.unsqueeze(0))
                out_c.append(torch.ones((1,), dtype=torch.float32))
                continue

            # Greedy batched cover: process in chunks of 256 for fast BLAS SGEMM
            proto_sums: list[torch.Tensor] = []
            proto_unit = torch.empty((0, zc.shape[1]), dtype=torch.float32)
            proto_cnts: list[float] = []
            chunk = 256
            for start in range(0, K, chunk):
                blk = zc[start : start + chunk]
                # Match against existing prototypes first (single SGEMM!)
                if proto_unit.shape[0] > 0:
                    sims = blk @ proto_unit.t()  # (B, M_c)
                    max_s, best_j = sims.max(dim=1)
                else:
                    max_s = torch.full((blk.shape[0],), -2.0)
                    best_j = torch.zeros((blk.shape[0],), dtype=torch.long)

                unmatched: list[int] = []
                for bi in range(blk.shape[0]):
                    if float(max_s[bi]) >= sim_threshold:
                        j = int(best_j[bi])
                        proto_sums[j] = proto_sums[j] + blk[bi]
                        proto_cnts[j] += 1.0
                    else:
                        unmatched.append(bi)

                # Within unmatched items of this block, greedily open new prototypes
                if unmatched:
                    sub = blk[unmatched]  # (U, D)
                    sim_sub = sub @ sub.t()  # (U, U)
                    used = [False] * len(unmatched)
                    new_units: list[torch.Tensor] = []
                    for ui_idx in range(len(unmatched)):
                        if used[ui_idx]:
                            continue
                        members = [
                            uj for uj in range(ui_idx, len(unmatched))
                            if (not used[uj]) and float(sim_sub[ui_idx, uj]) >= sim_threshold
                        ]
                        for uj in members:
                            used[uj] = True
                        svec = sub[members].sum(dim=0)
                        proto_sums.append(svec)
                        proto_cnts.append(float(len(members)))
                        new_units.append(F.normalize(svec.unsqueeze(0), p=2.0, dim=-1))
                    if new_units:
                        proto_unit = torch.cat([proto_unit, *new_units], dim=0)

                # Refresh normalized prototype table for matched updates
                if proto_sums:
                    proto_unit = F.normalize(torch.stack(proto_sums, dim=0), p=2.0, dim=-1)

            m_c = len(proto_sums)
            out_z.append(proto_unit)
            out_u.append(uc.unsqueeze(0).expand(m_c, -1).clone())
            out_c.append(torch.tensor(proto_cnts, dtype=torch.float32))

        return torch.cat(out_z, dim=0), torch.cat(out_u, dim=0), torch.cat(out_c, dim=0)

    # Fallback when max_btn_l1 > 0: simple greedy pass
    z_np = Z_cpu.numpy()
    u_np = U_cpu.numpy()
    proto_z = np.empty_like(z_np)
    proto_u = np.empty_like(u_np)
    counts = np.zeros((n,), dtype=np.float32)
    m = 0
    for i in range(n):
        zi, ui = z_np[i], u_np[i]
        if m == 0:
            proto_z[0], proto_u[0], counts[0], m = zi, ui, 1.0, 1
            continue
        sims = proto_z[:m] @ zi
        best = int(np.argmax(sims))
        if sims[best] >= sim_threshold and float(np.abs(proto_u[best] - ui).sum()) <= max_btn_l1:
            c = counts[best]
            new_z = proto_z[best] * c + zi
            norm = float(np.linalg.norm(new_z))
            if norm > 1e-8:
                proto_z[best] = new_z / norm
            proto_u[best] = (proto_u[best] * c + ui) / (c + 1.0)
            counts[best] = c + 1.0
        else:
            proto_z[m], proto_u[m], counts[m] = zi, ui, 1.0
            m += 1

    return (
        torch.from_numpy(proto_z[:m].copy()),
        torch.from_numpy(proto_u[:m].copy()),
        torch.from_numpy(counts[:m].copy()),
    )


def compile_recurrent_vod_hopfield_weights(
    segments: Sequence[VodSegmentSpec],
    *,
    beta: float = 280.0,
    gamma: float = 12.0,
    stride: int = 1,
    motion_gap: int = 3,
    ctx_alpha: float = 0.12,
    ctx_weight: float = 0.22,
    compress_sim_threshold: float | None = 0.985,
    compress_max_btn_l1: float = 0.0,
    min_active_button_frac: float = 0.25,
) -> tuple[RecurrentVodHopfieldNet, dict[str, Any]]:
    """Compile ShinyZeni VODs directly into a Recurrent Visual-Context Hopfield network."""
    encoder = RecurrentVodHopfieldNet(num_memories=1, ctx_alpha=ctx_alpha, ctx_weight=ctx_weight)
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

            if seg.button_lag_frames != 0:
                shifted = np.zeros_like(btns)
                lag = int(seg.button_lag_frames)
                if lag > 0:
                    shifted[:-lag] = btns[lag:]
                else:
                    shifted[-lag:] = btns[:lag]
                btns = shifted

            # Compute frame-by-frame z_now and c_now in batch, then run causal EMA trace
            t_cur = torch.from_numpy(frames[motion_gap:]).permute(0, 3, 1, 2).float() / 255.0
            t_prv = torch.from_numpy(frames[:-motion_gap]).permute(0, 3, 1, 2).float() / 255.0
            z_all, c_all = encoder.encode_frame_and_coarse(t_cur, t_prv)

            T = int(z_all.shape[0])
            h_trace = torch.empty((T, CTX_FEAT_DIM), dtype=torch.float32)
            h_cur = torch.zeros((CTX_FEAT_DIM,), dtype=torch.float32)
            one_m_a = 1.0 - float(ctx_alpha)
            a = float(ctx_alpha)
            for t in range(T):
                h_cur = one_m_a * h_cur + a * c_all[t]
                h_trace[t] = h_cur

            c_unit = F.normalize(h_trace, p=2.0, dim=-1)
            q_all = F.normalize(
                torch.cat((z_all, float(ctx_weight) * c_unit), dim=-1), p=2.0, dim=-1
            )
            u_all = torch.from_numpy(btns[motion_gap:].astype(np.float32))

            step = max(1, int(stride))
            q_sub = q_all[::step]
            u_sub = u_all[::step]
            active_frac = float((u_sub.sum(dim=1) > 0).float().mean())
            if active_frac < min_active_button_frac:
                continue
            all_keys.append(q_sub)
            all_vals.append(u_sub)
            seg_stats.append(
                {
                    "vod_id": seg.vod_id,
                    "label": seg.label,
                    "start_s": seg.start_s,
                    "duration_s": seg.duration_s,
                    "button_lag_frames": seg.button_lag_frames,
                    "raw_frames": int(q_sub.shape[0]),
                    "active_button_frac": round(active_frac, 3),
                }
            )

    Z_raw = torch.cat(all_keys, dim=0)
    U_raw = torch.cat(all_vals, dim=0)
    raw_count = int(Z_raw.shape[0])

    if compress_sim_threshold is not None:
        Z, U, counts = compress_hopfield_memories(
            Z_raw,
            U_raw,
            sim_threshold=float(compress_sim_threshold),
            max_btn_l1=float(compress_max_btn_l1),
        )
        avg_merge = float(counts.mean().item()) if len(counts) else 1.0
    else:
        Z, U = Z_raw, U_raw
        avg_merge = 1.0

    M = int(Z.shape[0])
    net = RecurrentVodHopfieldNet(num_memories=M, ctx_alpha=ctx_alpha, ctx_weight=ctx_weight)
    with torch.no_grad():
        net.key_proj.weight.copy_(beta * Z)
        net.key_proj.bias.copy_(-0.5 * beta * (Z * Z).sum(dim=-1))
        net.val_proj.weight.copy_(gamma * U.t())
        net.val_proj.bias.fill_(-0.5 * gamma)

    net.eval()
    total_params = sum(p.numel() for p in net.parameters())
    meta = {
        "architecture": "RecurrentVodHopfieldNet",
        "training_steps": 0,
        "backprop_used": False,
        "uses_ram_at_inference": False,
        "input_modality": "raw_256x224_rgb_pixels_only",
        "raw_frames_compiled": raw_count,
        "num_memories": M,
        "compression_ratio": round(raw_count / max(1, M), 2),
        "avg_frames_per_prototype": round(avg_merge, 2),
        "compress_sim_threshold": compress_sim_threshold,
        "feature_dim": RECURRENT_FEAT_DIM,
        "ctx_alpha": ctx_alpha,
        "ctx_weight": ctx_weight,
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
    *,
    half_precision: bool = False,
) -> None:
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sd = {
        k: (v.half() if (half_precision and k == "key_proj.weight") else v)
        for k, v in net.state_dict().items()
    }
    torch.save(
        {
            "architecture": "VodHopfieldVisualNet",
            "num_memories": net.num_memories,
            "state_dict": sd,
            "metadata": metadata,
        },
        out_path,
    )


def load_vod_hopfield_weights(
    path: Path | str,
) -> tuple[VodHopfieldVisualNet, dict[str, Any]]:
    payload = torch.load(Path(path), map_location="cpu", weights_only=False)
    net = VodHopfieldVisualNet(num_memories=int(payload["num_memories"]))
    sd = {k: v.float() for k, v in payload["state_dict"].items()}
    net.load_state_dict(sd)
    net.eval()
    return net, payload["metadata"]


def save_recurrent_vod_hopfield_weights(
    path: Path | str,
    net: RecurrentVodHopfieldNet,
    metadata: dict[str, Any],
    *,
    half_precision: bool = True,
) -> None:
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sd = {
        k: (v.half() if (half_precision and k == "key_proj.weight") else v)
        for k, v in net.state_dict().items()
    }
    torch.save(
        {
            "architecture": "RecurrentVodHopfieldNet",
            "num_memories": net.num_memories,
            "ctx_alpha": float(net.ctx_alpha.item()),
            "ctx_weight": float(net.ctx_weight.item()),
            "state_dict": sd,
            "metadata": metadata,
        },
        out_path,
    )


def load_recurrent_vod_hopfield_weights(
    path: Path | str,
) -> tuple[RecurrentVodHopfieldNet, dict[str, Any]]:
    payload = torch.load(Path(path), map_location="cpu", weights_only=False)
    net = RecurrentVodHopfieldNet(
        num_memories=int(payload["num_memories"]),
        ctx_alpha=float(payload.get("ctx_alpha", 0.06)),
        ctx_weight=float(payload.get("ctx_weight", 0.45)),
    )
    sd = {k: v.float() for k, v in payload["state_dict"].items()}
    net.load_state_dict(sd)
    net.eval()
    return net, payload["metadata"]
