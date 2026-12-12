"""Multi-task visual classifier for Super Metroid VOD analysis.

Predicts per-frame from 60fps 256x224 game video (with YouTube capture
domain augmentation):
  1. Samus screen position (sx, sy) and visibility (Stage A: SamusLocatorNet).
  2. Semantic pose (12 classes), fine WRAM pose ID (top-K $0A1C codes),
     facing direction (left/right), SNES-12 controller buttons (multi-label
     inverse dynamics), and per-frame pixel velocity (dx, dy)
     (Stage B: PoseButtonNet).
  3. Automatic input-display lag calibration (estimate_button_offset) via
     cross-correlation between visual button predictions and an overlay
     button stream (handles unknown +/- frame offset on online VODs).

Ground-truth training clips are rendered directly from our Clean PRKD
emulator replay (saved row entry states + action tape), giving exact
(sx, sy, pose, facing, buttons, dx, dy) labels across all 202 rooms and
all three suits (Power, Gravity, Varia).
"""

from __future__ import annotations

import json
import math
import multiprocessing as mp
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

from super_metroid.paths import GAME_DIR

# ---------------------------------------------------------------------------
# Constants: SNES geometry, buttons, semantic pose taxonomy
# ---------------------------------------------------------------------------

SNES_W = 256
SNES_H = 224
HUD_H = 32
PLAY_H = SNES_H - HUD_H  # 192 (rows 32..223)

LOC_H = 96
LOC_W = 128
CROP_SIZE = 48
WIDE_SIZE = 112

SNES12_NAMES: tuple[str, ...] = (
    "B", "Y", "Select", "Start", "Up", "Down", "Left", "Right", "A", "X", "L", "R"
)
# Gameplay-relevant buttons used for input-display lag cross-correlation
# (ordered with strongest sharp visual edges: Jump A, Left, Right, Shoot X, Down, Up)
OFFSET_SYNC_BUTTONS: tuple[tuple[int, float], ...] = (
    (8, 2.0),   # A (Jump)
    (6, 1.5),   # Left
    (7, 1.5),   # Right
    (9, 1.5),   # X (Shoot)
    (5, 1.2),   # Down (Crouch / Morph)
    (4, 0.8),   # Up (Aim up)
    (0, 0.8),   # B (Dash)
)

POSE_CLASSES: tuple[str, ...] = (
    "stand",       # 0: standing / idle / landing
    "run",         # 1: running / dashing
    "jump",        # 2: normal / gun jump
    "spin_jump",   # 3: somersault / space jump / screw
    "wall_jump",   # 4: wall latch / wall kick
    "fall",        # 5: falling
    "crouch",      # 6: crouching / kneeling
    "morph_ball",  # 7: morphed / rolling / air ball
    "speed_spark", # 8: speed booster echo / shinespark charge / sparking
    "turn",        # 9: turning around (ground or air)
    "knockback",   # 10: damage knockback / hurt
    "other",       # 11: elevator / grapple / cutscene / unknown
)
POSE_TO_IDX: dict[str, int] = {name: i for i, name in enumerate(POSE_CLASSES)}

_WALL_JUMP_POSES = frozenset({0x81, 0x82, 0x83, 0x84})
_SPARK_POSES = frozenset({0xC7, 0xC8, 0xC9, 0xCA, 0xCB, 0xCC, 0xCD, 0xCE, 0xCF, 0xD0})
_MORPH_POSES = frozenset({
    0x1D, 0x1E, 0x1F, 0x31, 0x32, 0x41, 0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E, 0x7F, 0x80
})
_CROUCH_POSES = frozenset({0x27, 0x28, 0x71, 0x72, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78})
_KNOCKBACK_POSES = frozenset({0x89, 0x8A, 0x8B, 0x8C, 0xE7, 0xE8})

DEFAULT_MODEL_DIR = GAME_DIR / "models" / "vod_pose_btn"
DEFAULT_DATASET_PATH = DEFAULT_MODEL_DIR / "emu_train_dataset.npz"
DEFAULT_CKPT_PATH = DEFAULT_MODEL_DIR / "vod_classifier.pt"

DEFAULT_PRKD_STEM = (
    GAME_DIR / "recordings" / "speed_benchmarks" / "prkd_v4" / "prkd_v4_opus_sub50_clean"
)
DEFAULT_STATE_DIR = (
    GAME_DIR
    / "custom_integrations"
    / "SuperMetroid-Snes"
    / "scratch"
    / "prkd_v4_rows_chain_ridley_finish"
)


def map_coarse_pose(
    pose: int,
    mtype: int,
    speed_counter: int = 0,
    shinespark_timer: int = 0,
) -> int:
    """Map WRAM ($0A1C, $0A1F, $0B3E, $0A68) to a canonical 12-class pose index."""
    if mtype == 0x15 or pose in _KNOCKBACK_POSES:
        return POSE_TO_IDX["knockback"]
    if (
        pose in _SPARK_POSES
        or mtype in (0x1A, 0x1B)
        or (speed_counter >> 8) >= 4
        or shinespark_timer > 0
    ):
        return POSE_TO_IDX["speed_spark"]
    if mtype == 0x14 or pose in _WALL_JUMP_POSES:
        return POSE_TO_IDX["wall_jump"]
    if mtype in (0x04, 0x07, 0x08, 0x11, 0x12, 0x13) or pose in _MORPH_POSES:
        return POSE_TO_IDX["morph_ball"]
    if mtype == 0x05 or pose in _CROUCH_POSES:
        return POSE_TO_IDX["crouch"]
    if mtype == 0x03:
        return POSE_TO_IDX["spin_jump"]
    if mtype == 0x02:
        return POSE_TO_IDX["jump"]
    if mtype == 0x06:
        return POSE_TO_IDX["fall"]
    if mtype == 0x01:
        return POSE_TO_IDX["run"]
    if mtype in (0x0E, 0x0F, 0x10, 0x17, 0x18, 0x19):
        return POSE_TO_IDX["turn"]
    if mtype == 0x00:
        return POSE_TO_IDX["stand"]
    return POSE_TO_IDX["other"]


# ---------------------------------------------------------------------------
# Emulator ground-truth dataset generation (parallel across rooms)
# ---------------------------------------------------------------------------

def _extract_samus_crops(
    frame_rgb: np.ndarray,
    sx: float,
    sy: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Extract (48x48 tight crop, 48x48 downsampled 112x112 wide crop) around (sx, sy)."""
    h, w, _ = frame_rgb.shape
    cx = int(round(sx))
    cy = int(round(sy))
    # Pad image symmetrically with border replicate so edge positions stay centered
    pad = WIDE_SIZE // 2 + 4
    padded = cv2.copyMakeBorder(
        frame_rgb, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(0, 0, 0)
    )
    pcx = cx + pad
    pcy = cy + pad

    r_t = CROP_SIZE // 2
    tight = padded[pcy - r_t : pcy + r_t, pcx - r_t : pcx + r_t]

    r_w = WIDE_SIZE // 2
    wide_raw = padded[pcy - r_w : pcy + r_w, pcx - r_w : pcx + r_w]
    wide = cv2.resize(wide_raw, (CROP_SIZE, CROP_SIZE), interpolation=cv2.INTER_AREA)
    return tight, wide


def _render_rows_worker(task: dict[str, Any]) -> dict[str, Any]:
    """Worker: replay assigned PRKD rows from saved entry states and sample 5-frame clips."""
    from retro_harness.env import read_state_bytes
    from super_metroid.dev.common import make_dev_env

    state_dir = Path(task["state_dir"])
    actions = np.load(task["tape_npz"])["actions"]
    row_specs: list[dict[str, Any]] = task["rows"]
    stride: int = int(task["stride"])
    max_per_row: int = int(task["max_per_row"])

    env = make_dev_env()
    env.reset()

    loc_frames: list[np.ndarray] = []    # (3, 96, 128, 3) uint8
    tight_clips: list[np.ndarray] = []   # (5, 48, 48, 3) uint8
    wide_clips: list[np.ndarray] = []    # (5, 48, 48, 3) uint8
    meta_rows: list[list[float]] = []    # [row, room, sx, sy, coarse, fine, facing, dx, dy, suit, vis]
    btn_rows: list[np.ndarray] = []      # (12,) uint8

    try:
        for spec in row_specs:
            rn = int(spec["row"])
            st_path = state_dir / f"v4_row_{rn:03d}_entry.state"
            if not st_path.is_file():
                continue
            start_f = int(spec["start_frame"])
            n_frames = int(spec["frames"])
            if n_frames < 8 or start_f + n_frames > len(actions):
                continue

            env.em.set_state(read_state_bytes(st_path))
            frames: list[np.ndarray] = []
            wram_info: list[tuple[int, int, float, float, int, int, int, int, int, int, int]] = []
            row_acts: list[np.ndarray] = []

            for t in range(n_frames):
                act = actions[start_f + t]
                obs, *_ = env.step(act)
                m = env.data.memory.blocks[0x7E0000]
                u16 = lambda a: int(m[a]) | (int(m[a + 1]) << 8)
                gs = u16(0x0998)
                room = u16(0x079B)
                wx = u16(0x0AF6) + m[0x0AF9] / 256.0
                wy = u16(0x0AFA) + m[0x0AFD] / 256.0
                scx = u16(0x0911)
                scy = u16(0x0915)
                pose = u16(0x0A1C)
                facing = 1 if int(m[0x0A1E]) == 8 else 0
                mtype = int(m[0x0A1F])
                spd = u16(0x0B3E)
                spk = u16(0x0A68)
                items = u16(0x09A2)
                suit = 2 if (items & 0x0020) else (1 if (items & 0x0001) else 0)
                frames.append(obs.copy())
                wram_info.append((gs, room, wx, wy, scx, scy, pose, facing, mtype, spd, spk, suit))
                row_acts.append(act.astype(np.uint8))

            # Collect valid gameplay indices with 2-frame margin on both sides
            valid_idx = [
                i
                for i in range(2, len(frames) - 2)
                if wram_info[i][0] == 8
                and wram_info[i - 1][0] == 8
                and wram_info[i + 1][0] == 8
            ]
            if not valid_idx:
                continue

            # Ensure rare poses (wall_jump, speed_spark, knockback, crouch, morph) are oversampled
            chosen_set: set[int] = set(valid_idx[::stride])
            for i in valid_idx:
                gs, room, wx, wy, scx, scy, pose, facing, mtype, spd, spk, suit = wram_info[i]
                cp = map_coarse_pose(pose, mtype, spd, spk)
                if cp in (4, 6, 8, 9, 10):
                    chosen_set.add(i)
            chosen = sorted(chosen_set)
            if len(chosen) > max_per_row:
                step = len(chosen) / max_per_row
                chosen = [chosen[int(k * step)] for k in range(max_per_row)]

            for i in chosen:
                gs, room, wx, wy, scx, scy, pose, facing, mtype, spd, spk, suit = wram_info[i]
                sx = wx - scx
                sy = wy - scy
                vis = 1.0 if (4.0 <= sx <= SNES_W - 5.0 and HUD_H + 4.0 <= sy <= SNES_H - 5.0) else 0.0
                if vis < 0.5:
                    continue

                # Frame-to-frame world velocity (clamped against warp spikes)
                wx_next, wy_next = wram_info[i + 1][2], wram_info[i + 1][3]
                dx = float(np.clip(wx_next - wx, -16.0, 16.0))
                dy = float(np.clip(wy_next - wy, -16.0, 16.0))

                # 3-frame playfield downsampled to 96x128 for locator
                loc3 = np.stack(
                    [
                        cv2.resize(
                            frames[i + k][HUD_H:SNES_H],
                            (LOC_W, LOC_H),
                            interpolation=cv2.INTER_AREA,
                        )
                        for k in (-1, 0, 1)
                    ],
                    axis=0,
                )

                # 5-frame Samus-centered crops (fixed on center frame's screen pos (sx, sy)
                # so the network observes Samus's relative screen motion across [-2..+2]!)
                t_list, w_list = [], []
                for k in (-2, -1, 0, 1, 2):
                    tc, wc = _extract_samus_crops(frames[i + k], sx, sy)
                    t_list.append(tc)
                    w_list.append(wc)
                tight5 = np.stack(t_list, axis=0)
                wide5 = np.stack(w_list, axis=0)

                cp = map_coarse_pose(pose, mtype, spd, spk)
                loc_frames.append(loc3)
                tight_clips.append(tight5)
                wide_clips.append(wide5)
                meta_rows.append([
                    float(rn), float(room), float(sx), float(sy),
                    float(cp), float(pose), float(facing),
                    dx, dy, float(suit), vis,
                ])
                # Note: actions[i] was the input that produced frames[i] from frames[i-1];
                # for inverse dynamics predicting buttons at state t (frames[i] -> frames[i+1]),
                # row_acts[i + 1] is the button pressed ON frame i to produce frame i+1!
                btn_rows.append(row_acts[i + 1])
    finally:
        env.close()

    if not loc_frames:
        return {"count": 0}
    return {
        "count": len(loc_frames),
        "loc": np.stack(loc_frames, axis=0),
        "tight": np.stack(tight_clips, axis=0),
        "wide": np.stack(wide_clips, axis=0),
        "meta": np.asarray(meta_rows, dtype=np.float32),
        "buttons": np.stack(btn_rows, axis=0),
    }


def generate_training_dataset(
    *,
    stem: Path = DEFAULT_PRKD_STEM,
    state_dir: Path = DEFAULT_STATE_DIR,
    out_path: Path = DEFAULT_DATASET_PATH,
    stride: int = 5,
    max_per_row: int = 260,
    workers: int = 12,
    max_rows: int | None = None,
) -> dict[str, Any]:
    """Generate labeled multi-room emulator dataset for SamusLocatorNet + PoseButtonNet."""
    t0 = time.time()
    rep = json.loads(stem.with_suffix(".json").read_text())
    rows = rep["rows"]
    starts = [0]
    for r in rows[:-1]:
        starts.append(starts[-1] + int(r["frames"]))

    row_specs = []
    for idx in range(1, len(rows)):
        row_specs.append({
            "row": int(rows[idx]["row"]),
            "start_frame": starts[idx],
            "frames": int(rows[idx]["frames"]),
        })
    if max_rows is not None:
        row_specs = row_specs[:max_rows]

    n_workers = max(1, min(workers, len(row_specs)))
    buckets: list[list[dict[str, Any]]] = [[] for _ in range(n_workers)]
    for i, sp in enumerate(row_specs):
        buckets[i % n_workers].append(sp)

    tasks = [
        {
            "state_dir": str(state_dir),
            "tape_npz": str(stem.with_suffix(".npz")),
            "rows": b,
            "stride": stride,
            "max_per_row": max_per_row,
        }
        for b in buckets
        if b
    ]

    ctx = mp.get_context("spawn")
    if len(tasks) == 1:
        results = [_render_rows_worker(tasks[0])]
    else:
        with ctx.Pool(len(tasks)) as pool:
            results = pool.map(_render_rows_worker, tasks)

    valid_res = [r for r in results if r["count"] > 0]
    loc = np.concatenate([r["loc"] for r in valid_res], axis=0)
    tight = np.concatenate([r["tight"] for r in valid_res], axis=0)
    wide = np.concatenate([r["wide"] for r in valid_res], axis=0)
    meta = np.concatenate([r["meta"] for r in valid_res], axis=0)
    buttons = np.concatenate([r["buttons"] for r in valid_res], axis=0)

    # Top-48 fine WRAM pose IDs covering >97% of frames
    fine_raw = meta[:, 5].astype(np.int32)
    uniq, counts = np.unique(fine_raw, return_counts=True)
    top_fine = uniq[np.argsort(-counts)[:48]].astype(np.int32)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(
        out_path,
        loc=loc,
        tight=tight,
        wide=wide,
        meta=meta,
        buttons=buttons,
        top_fine_poses=top_fine,
    )

    coarse = meta[:, 4].astype(np.int32)
    class_dist = {POSE_CLASSES[i]: int((coarse == i).sum()) for i in range(len(POSE_CLASSES))}
    summary = {
        "out_path": str(out_path),
        "samples": int(len(meta)),
        "unique_rows": int(len(np.unique(meta[:, 0]))),
        "elapsed_s": round(time.time() - t0, 2),
        "class_distribution": class_dist,
        "button_duty": {
            SNES12_NAMES[i]: round(float(buttons[:, i].mean()), 4)
            for i in range(len(SNES12_NAMES))
        },
        "top_fine_poses": [int(x) for x in top_fine],
    }
    out_path.with_suffix(".json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


# ---------------------------------------------------------------------------
# YouTube capture domain augmentation (runs on GPU/CPU fast!)
# ---------------------------------------------------------------------------

def _augment_youtube_batch(x: torch.Tensor, *, p_blur: float = 0.55) -> torch.Tensor:
    """Apply capture-card + YouTube compression/scaling domain augmentation.

    ``x`` has shape ``(B, C, H, W)`` in ``[0, 1]`` where ``C`` is a multiple of 3.
    """
    b, c, h, w = x.shape
    t_frames = c // 3
    v = x.view(b, t_frames, 3, h, w)

    # Per-sample global brightness / contrast / gamma / RGB channel gain
    gain = torch.empty((b, 1, 3, 1, 1), device=x.device).uniform_(0.84, 1.16)
    bias = torch.empty((b, 1, 3, 1, 1), device=x.device).uniform_(-0.06, 0.06)
    gamma = torch.empty((b, 1, 1, 1, 1), device=x.device).uniform_(0.85, 1.18)
    v = (v.clamp(1e-4, 1.0) ** gamma) * gain + bias

    # Mild saturation jitter (simulates BT.601/BT.709 color conversion in OBS/YouTube)
    luma = 0.299 * v[:, :, 0:1] + 0.587 * v[:, :, 1:2] + 0.114 * v[:, :, 2:3]
    sat = torch.empty((b, 1, 1, 1, 1), device=x.device).uniform_(0.80, 1.20)
    v = luma + sat * (v - luma)

    v = v.view(b, c, h, w).clamp(0.0, 1.0)

    # Simulate YouTube 4:2:0 + resize blur on a random subset of samples
    if p_blur > 0:
        mask = (torch.rand((b, 1, 1, 1), device=x.device) < p_blur).float()
        blurred = F.avg_pool2d(F.pad(v, (1, 1, 1, 1), mode="reflect"), kernel_size=3, stride=1)
        alpha = torch.empty((b, 1, 1, 1), device=x.device).uniform_(0.25, 0.85) * mask
        v = v * (1.0 - alpha) + blurred * alpha

    # Additive compression / quantization noise
    noise_std = torch.empty((b, 1, 1, 1), device=x.device).uniform_(0.0, 0.03)
    v = (v + torch.randn_like(v) * noise_std).clamp(0.0, 1.0)
    return v


# ---------------------------------------------------------------------------
# Stage A: SamusLocatorNet (spatial heatmap + soft-argmax)
# ---------------------------------------------------------------------------

class _ConvBlock(nn.Module):
    def __init__(self, c_in: int, c_out: int, stride: int = 1) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(c_in, c_out, 3, stride=stride, padding=1, bias=False),
            nn.BatchNorm2d(c_out),
            nn.SiLU(inplace=True),
            nn.Conv2d(c_out, c_out, 3, stride=1, padding=1, bias=False),
            nn.BatchNorm2d(c_out),
            nn.SiLU(inplace=True),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)


class SamusLocatorNet(nn.Module):
    """Lightweight U-Net predicting Samus's playfield (sx, sy) from 3 RGB frames.

    Input: ``(B, 11, 96, 128)`` = 3 RGB frames ``[t-1, t, t+1]`` (9 ch)
           + 2 grayscale abs frame-diff channels ``|t - (t-1)|, |(t+1) - t|``.
    Output:
      - ``heatmap_logits``: ``(B, 1, 24, 32)`` spatial logits
      - ``xy_norm``: ``(B, 2)`` soft-argmax in ``[0, 1] x [0, 1]`` over playfield
      - ``vis_logit``: ``(B,)`` Samus visibility logit
    """

    def __init__(self) -> None:
        super().__init__()
        self.enc1 = _ConvBlock(11, 32, stride=1)   # 96x128
        self.enc2 = _ConvBlock(32, 64, stride=2)   # 48x64
        self.enc3 = _ConvBlock(64, 96, stride=2)   # 24x32
        self.enc4 = _ConvBlock(96, 128, stride=2)  # 12x16
        self.dec3 = _ConvBlock(128 + 96, 96, stride=1)  # 24x32
        self.head_hm = nn.Conv2d(96, 1, kernel_size=1)
        self.head_vis = nn.Sequential(
            nn.AdaptiveAvgPool2d(1),
            nn.Flatten(),
            nn.Linear(128, 1),
        )
        # Precomputed normalized coordinate grids for soft-argmax over 24x32
        gy = torch.linspace(0.5 / 24.0, 1.0 - 0.5 / 24.0, 24).view(1, 1, 24, 1)
        gx = torch.linspace(0.5 / 32.0, 1.0 - 0.5 / 32.0, 32).view(1, 1, 1, 32)
        self.register_buffer("grid_x", gx)
        self.register_buffer("grid_y", gy)

    @staticmethod
    def build_input(rgb3: torch.Tensor) -> torch.Tensor:
        """``rgb3``: ``(B, 9, 96, 128)`` -> ``(B, 11, 96, 128)`` with motion diff."""
        f_prev = rgb3[:, 0:3]
        f_curr = rgb3[:, 3:6]
        f_next = rgb3[:, 6:9]
        d1 = (f_curr - f_prev).abs().mean(dim=1, keepdim=True)
        d2 = (f_next - f_curr).abs().mean(dim=1, keepdim=True)
        return torch.cat([rgb3, d1, d2], dim=1)

    def forward(self, rgb3: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        x = self.build_input(rgb3)
        e1 = self.enc1(x)
        e2 = self.enc2(e1)
        e3 = self.enc3(e2)
        e4 = self.enc4(e3)
        u3 = F.interpolate(e4, size=e3.shape[-2:], mode="bilinear", align_corners=False)
        d3 = self.dec3(torch.cat([u3, e3], dim=1))
        hm_logits = self.head_hm(d3)  # (B, 1, 24, 32)
        b = hm_logits.shape[0]
        probs = F.softmax(hm_logits.view(b, -1), dim=-1).view(b, 1, 24, 32)
        px = (probs * self.grid_x).sum(dim=(2, 3))
        py = (probs * self.grid_y).sum(dim=(2, 3))
        xy_norm = torch.cat([px, py], dim=1)  # (B, 2)
        vis_logit = self.head_vis(e4).squeeze(-1)
        return hm_logits, xy_norm, vis_logit


# ---------------------------------------------------------------------------
# Stage B: PoseButtonNet (5-frame dual-scale Samus temporal classifier / IDM)
# ---------------------------------------------------------------------------

class PoseButtonNet(nn.Module):
    """Dual-scale 5-frame temporal CNN predicting pose, facing, buttons, velocity.

    Inputs:
      - ``tight5``: ``(B, 15, 48, 48)`` 5 RGB frames centered on Samus (1:1 SNES px)
      - ``wide5``:  ``(B, 15, 48, 48)`` 5 RGB frames of 112x112 surrounding context
    Outputs dict:
      - ``pose_coarse``: ``(B, 12)`` logits
      - ``pose_fine``:   ``(B, n_fine)`` logits
      - ``facing``:      ``(B, 2)`` logits (0=left, 1=right)
      - ``buttons``:     ``(B, 12)`` SNES-12 logits
      - ``vel_xy``:      ``(B, 2)`` predicted pixel velocity (dx, dy)
    """

    def __init__(self, n_fine: int = 49) -> None:
        super().__init__()
        self.n_fine = n_fine
        self.tight_enc = nn.Sequential(
            _ConvBlock(15, 48, stride=1),   # 48x48
            _ConvBlock(48, 96, stride=2),   # 24x24
            _ConvBlock(96, 160, stride=2),  # 12x12
            _ConvBlock(160, 224, stride=2), # 6x6
            nn.AdaptiveAvgPool2d(1),
            nn.Flatten(),
        )
        self.wide_enc = nn.Sequential(
            _ConvBlock(15, 32, stride=2),   # 24x24
            _ConvBlock(32, 64, stride=2),   # 12x12
            _ConvBlock(64, 128, stride=2),  # 6x6
            nn.AdaptiveAvgPool2d(1),
            nn.Flatten(),
        )
        self.trunk = nn.Sequential(
            nn.Linear(224 + 128, 320),
            nn.LayerNorm(320),
            nn.SiLU(inplace=True),
            nn.Dropout(0.15),
            nn.Linear(320, 256),
            nn.LayerNorm(256),
            nn.SiLU(inplace=True),
        )
        self.head_coarse = nn.Linear(256, len(POSE_CLASSES))
        self.head_fine = nn.Linear(256, n_fine)
        self.head_facing = nn.Linear(256, 2)
        self.head_buttons = nn.Linear(256, len(SNES12_NAMES))
        self.head_vel = nn.Linear(256, 2)

    def forward(self, tight5: torch.Tensor, wide5: torch.Tensor) -> dict[str, torch.Tensor]:
        ft = self.tight_enc(tight5)
        fw = self.wide_enc(wide5)
        h = self.trunk(torch.cat([ft, fw], dim=1))
        return {
            "pose_coarse": self.head_coarse(h),
            "pose_fine": self.head_fine(h),
            "facing": self.head_facing(h),
            "buttons": self.head_buttons(h),
            "vel_xy": self.head_vel(h),
        }


# ---------------------------------------------------------------------------
# PyTorch Datasets & Training Pipeline
# ---------------------------------------------------------------------------

class _LocatorDataset(Dataset):
    def __init__(self, loc: np.ndarray, meta: np.ndarray, indices: np.ndarray, augment: bool) -> None:
        self.loc = loc
        self.meta = meta
        self.indices = indices
        self.augment = augment

    def __len__(self) -> int:
        return len(self.indices)

    def __getitem__(self, k: int) -> tuple[torch.Tensor, torch.Tensor]:
        idx = int(self.indices[k])
        arr = self.loc[idx]  # (3, 96, 128, 3) uint8
        sx = float(self.meta[idx, 2])
        sy = float(self.meta[idx, 3]) - HUD_H

        # Random spatial jitter (+/- 2px in loc coords = +/- 4px in SNES coords) during training
        if self.augment and random.random() < 0.7:
            dx = random.randint(-2, 2)
            dy = random.randint(-2, 2)
            if dx != 0 or dy != 0:
                shifted = np.zeros_like(arr)
                x_s0, x_s1 = max(0, -dx), min(LOC_W, LOC_W - dx)
                x_d0, x_d1 = max(0, dx), min(LOC_W, LOC_W + dx)
                y_s0, y_s1 = max(0, -dy), min(LOC_H, LOC_H - dy)
                y_d0, y_d1 = max(0, dy), min(LOC_H, LOC_H + dy)
                shifted[:, y_d0:y_d1, x_d0:x_d1] = arr[:, y_s0:y_s1, x_s0:x_s1]
                arr = shifted
                sx = float(np.clip(sx + dx * (SNES_W / LOC_W), 0.0, SNES_W - 1.0))
                sy = float(np.clip(sy + dy * (PLAY_H / LOC_H), 0.0, PLAY_H - 1.0))

        # Horizontal flip augmentation (50%): preserves Samus visual symmetry!
        if self.augment and random.random() < 0.5:
            arr = arr[:, :, ::-1, :].copy()
            sx = (SNES_W - 1.0) - sx

        x = torch.from_numpy(arr.transpose(0, 3, 1, 2).reshape(9, LOC_H, LOC_W)).float() / 255.0
        target = torch.tensor([sx / SNES_W, sy / PLAY_H, 1.0], dtype=torch.float32)
        return x, target


class _PoseButtonDataset(Dataset):
    def __init__(
        self,
        tight: np.ndarray,
        wide: np.ndarray,
        meta: np.ndarray,
        buttons: np.ndarray,
        fine_map: dict[int, int],
        indices: np.ndarray,
        augment: bool,
    ) -> None:
        self.tight = tight
        self.wide = wide
        self.meta = meta
        self.buttons = buttons
        self.fine_map = fine_map
        self.indices = indices
        self.augment = augment

    def __len__(self) -> int:
        return len(self.indices)

    def __getitem__(self, k: int) -> tuple[torch.Tensor, ...]:
        idx = int(self.indices[k])
        t_arr = self.tight[idx]  # (5, 48, 48, 3)
        w_arr = self.wide[idx]   # (5, 48, 48, 3)

        # Simulate small +/- 3px locator error during training so Stage B is robust!
        if self.augment and random.random() < 0.75:
            dx = random.randint(-3, 3)
            dy = random.randint(-3, 3)
            if dx != 0 or dy != 0:
                shifted = np.zeros_like(t_arr)
                s0x, s1x = max(0, -dx), min(CROP_SIZE, CROP_SIZE - dx)
                d0x, d1x = max(0, dx), min(CROP_SIZE, CROP_SIZE + dx)
                s0y, s1y = max(0, -dy), min(CROP_SIZE, CROP_SIZE - dy)
                d0y, d1y = max(0, dy), min(CROP_SIZE, CROP_SIZE + dy)
                shifted[:, d0y:d1y, d0x:d1x] = t_arr[:, s0y:s1y, s0x:s1x]
                t_arr = shifted

        coarse = int(self.meta[idx, 4])
        fine_raw = int(self.meta[idx, 5])
        fine_idx = self.fine_map.get(fine_raw, len(self.fine_map))
        facing = int(self.meta[idx, 6])
        dx_v = float(self.meta[idx, 7])
        dy_v = float(self.meta[idx, 8])
        btns = self.buttons[idx].astype(np.float32).copy()

        # Note: horizontal flip is NOT applied blindly to fine_pose (left/right pose IDs differ),
        # so we keep fine_pose exact and let the 202-room bidirectional PRKD run supply both sides.
        tx = torch.from_numpy(t_arr.transpose(0, 3, 1, 2).reshape(15, CROP_SIZE, CROP_SIZE)).float() / 255.0
        wx = torch.from_numpy(w_arr.transpose(0, 3, 1, 2).reshape(15, CROP_SIZE, CROP_SIZE)).float() / 255.0
        return (
            tx,
            wx,
            torch.tensor(coarse, dtype=torch.long),
            torch.tensor(fine_idx, dtype=torch.long),
            torch.tensor(facing, dtype=torch.long),
            torch.from_numpy(btns),
            torch.tensor([dx_v, dy_v], dtype=torch.float32),
        )


def _gaussian_heatmap(xy_norm: torch.Tensor, h: int = 24, w: int = 32, sigma: float = 1.4) -> torch.Tensor:
    """Create 2D Gaussian target distribution over (h, w) for KL-div supervision."""
    b = xy_norm.shape[0]
    device = xy_norm.device
    yy = torch.arange(h, device=device, dtype=torch.float32).view(1, h, 1) + 0.5
    xx = torch.arange(w, device=device, dtype=torch.float32).view(1, 1, w) + 0.5
    cx = (xy_norm[:, 0] * w).view(b, 1, 1)
    cy = (xy_norm[:, 1] * h).view(b, 1, 1)
    g = torch.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2.0 * sigma * sigma))
    g = g / g.sum(dim=(1, 2), keepdim=True).clamp(min=1e-8)
    return g.view(b, h * w)


def train_models(
    *,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    ckpt_path: Path = DEFAULT_CKPT_PATH,
    loc_epochs: int = 12,
    pose_epochs: int = 14,
    batch_size: int = 128,
    lr: float = 2e-3,
    seed: int = 42,
) -> dict[str, Any]:
    """Train Stage A (SamusLocatorNet) and Stage B (PoseButtonNet) on GPU."""
    t0 = time.time()
    torch.manual_seed(seed)
    np.random.seed(seed)
    random.seed(seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    data = np.load(dataset_path)
    loc = data["loc"]
    tight = data["tight"]
    wide = data["wide"]
    meta = data["meta"]
    buttons = data["buttons"]
    top_fine = data["top_fine_poses"].astype(np.int32)
    fine_map = {int(p): i for i, p in enumerate(top_fine)}
    n_fine = len(top_fine) + 1

    # Room/row-stratified train/val split (every 7th row held out for unseen-room val!)
    rows = meta[:, 0].astype(np.int32)
    val_mask = (rows % 7) == 0
    if val_mask.sum() < 200:
        val_mask = (np.arange(len(meta)) % 10) == 0
    train_idx = np.nonzero(~val_mask)[0]
    val_idx = np.nonzero(val_mask)[0]

    # ---- Stage A: SamusLocatorNet ----
    loc_train_ds = _LocatorDataset(loc, meta, train_idx, augment=True)
    loc_val_ds = _LocatorDataset(loc, meta, val_idx, augment=False)
    loc_train_dl = DataLoader(loc_train_ds, batch_size=batch_size, shuffle=True, num_workers=4, pin_memory=True)
    loc_val_dl = DataLoader(loc_val_ds, batch_size=batch_size, shuffle=False, num_workers=2, pin_memory=True)

    locator = SamusLocatorNet().to(device)
    opt_loc = torch.optim.AdamW(locator.parameters(), lr=lr, weight_decay=1e-4)
    sched_loc = torch.optim.lr_scheduler.CosineAnnealingLR(opt_loc, T_max=loc_epochs)

    best_loc_err = 1e9
    best_loc_state = None
    loc_history = []

    for ep in range(1, loc_epochs + 1):
        locator.train()
        tr_loss = 0.0
        for bx, bt in loc_train_dl:
            bx = _augment_youtube_batch(bx.to(device, non_blocking=True))
            bt = bt.to(device, non_blocking=True)
            hm_logits, xy_pred, vis_logit = locator(bx)
            target_hm = _gaussian_heatmap(bt[:, :2])
            loss_hm = F.kl_div(F.log_softmax(hm_logits.view(bx.shape[0], -1), dim=-1), target_hm, reduction="batchmean")
            loss_xy = F.smooth_l1_loss(xy_pred, bt[:, :2]) * 10.0
            loss_vis = F.binary_cross_entropy_with_logits(vis_logit, bt[:, 2]) * 0.1
            loss = loss_hm + loss_xy + loss_vis
            opt_loc.zero_grad(set_to_none=True)
            loss.backward()
            opt_loc.step()
            tr_loss += float(loss.item()) * bx.shape[0]
        sched_loc.step()

        locator.eval()
        errs = []
        with torch.no_grad():
            for bx, bt in loc_val_dl:
                bx = bx.to(device, non_blocking=True)
                bt = bt.to(device, non_blocking=True)
                _, xy_pred, _ = locator(bx)
                dx = (xy_pred[:, 0] - bt[:, 0]) * SNES_W
                dy = (xy_pred[:, 1] - bt[:, 1]) * PLAY_H
                errs.append(torch.hypot(dx, dy).cpu().numpy())
        err_all = np.concatenate(errs)
        med_err = float(np.median(err_all))
        mean_err = float(np.mean(err_all))
        p90_err = float(np.percentile(err_all, 90))
        loc_history.append({"epoch": ep, "train_loss": round(tr_loss / len(train_idx), 4), "val_med_px": round(med_err, 2), "val_mean_px": round(mean_err, 2), "val_p90_px": round(p90_err, 2)})
        if mean_err < best_loc_err:
            best_loc_err = mean_err
            best_loc_state = {k: v.cpu() for k, v in locator.state_dict().items()}
        print(f"[Locator ep {ep:2d}/{loc_epochs}] loss={tr_loss/len(train_idx):.4f} val_med={med_err:.2f}px val_mean={mean_err:.2f}px p90={p90_err:.2f}px", flush=True)

    # ---- Stage B: PoseButtonNet ----
    pb_train_ds = _PoseButtonDataset(tight, wide, meta, buttons, fine_map, train_idx, augment=True)
    pb_val_ds = _PoseButtonDataset(tight, wide, meta, buttons, fine_map, val_idx, augment=False)
    pb_train_dl = DataLoader(pb_train_ds, batch_size=batch_size, shuffle=True, num_workers=4, pin_memory=True)
    pb_val_dl = DataLoader(pb_val_ds, batch_size=batch_size, shuffle=False, num_workers=2, pin_memory=True)

    # Mild inverse-sqrt class weights so rare poses (wall_jump, shinespark, knockback) get sharp recall
    tr_coarse = meta[train_idx, 4].astype(np.int32)
    cls_counts = np.bincount(tr_coarse, minlength=len(POSE_CLASSES)).astype(np.float32)
    cls_w = np.where(cls_counts > 0, (cls_counts.sum() / np.maximum(cls_counts, 1.0)) ** 0.35, 1.0)
    cls_w = torch.tensor(cls_w / cls_w.mean(), dtype=torch.float32, device=device)

    # Positive weights for rare buttons (capped at 5.0 so precision stays high)
    tr_btns = buttons[train_idx].astype(np.float32)
    pos_rate = tr_btns.mean(axis=0)
    pos_w = np.clip((1.0 - pos_rate) / np.maximum(pos_rate, 0.01), 1.0, 5.0)
    pos_w_t = torch.tensor(pos_w, dtype=torch.float32, device=device)

    pb_net = PoseButtonNet(n_fine=n_fine).to(device)
    opt_pb = torch.optim.AdamW(pb_net.parameters(), lr=lr, weight_decay=2e-4)
    sched_pb = torch.optim.lr_scheduler.CosineAnnealingLR(opt_pb, T_max=pose_epochs)

    best_pb_score = -1.0
    best_pb_state = None
    best_val_metrics: dict[str, Any] = {}
    pb_history = []

    for ep in range(1, pose_epochs + 1):
        pb_net.train()
        tr_loss = 0.0
        for tx, wx, yc, yf, yfac, yb, yv in pb_train_dl:
            tx = _augment_youtube_batch(tx.to(device, non_blocking=True))
            wx = _augment_youtube_batch(wx.to(device, non_blocking=True))
            yc = yc.to(device, non_blocking=True)
            yf = yf.to(device, non_blocking=True)
            yfac = yfac.to(device, non_blocking=True)
            yb = yb.to(device, non_blocking=True)
            yv = yv.to(device, non_blocking=True)

            out = pb_net(tx, wx)
            loss_c = F.cross_entropy(out["pose_coarse"], yc, weight=cls_w)
            loss_f = F.cross_entropy(out["pose_fine"], yf) * 0.6
            loss_fac = F.cross_entropy(out["facing"], yfac) * 0.5
            loss_b = F.binary_cross_entropy_with_logits(out["buttons"], yb, pos_weight=pos_w_t) * 1.4
            loss_v = F.smooth_l1_loss(out["vel_xy"], yv) * 0.25
            loss = loss_c + loss_f + loss_fac + loss_b + loss_v

            opt_pb.zero_grad(set_to_none=True)
            loss.backward()
            opt_pb.step()
            tr_loss += float(loss.item()) * tx.shape[0]
        sched_pb.step()

        pb_net.eval()
        c_preds, c_true = [], []
        f_preds, f_true = [], []
        fac_preds, fac_true = [], []
        b_probs, b_true = [], []
        v_errs = []
        with torch.no_grad():
            for tx, wx, yc, yf, yfac, yb, yv in pb_val_dl:
                out = pb_net(tx.to(device, non_blocking=True), wx.to(device, non_blocking=True))
                c_preds.append(out["pose_coarse"].argmax(dim=1).cpu().numpy())
                c_true.append(yc.numpy())
                f_preds.append(out["pose_fine"].argmax(dim=1).cpu().numpy())
                f_true.append(yf.numpy())
                fac_preds.append(out["facing"].argmax(dim=1).cpu().numpy())
                fac_true.append(yfac.numpy())
                b_probs.append(torch.sigmoid(out["buttons"]).cpu().numpy())
                b_true.append(yb.numpy())
                v_errs.append(torch.hypot(out["vel_xy"][:, 0].cpu() - yv[:, 0], out["vel_xy"][:, 1].cpu() - yv[:, 1]).numpy())

        cp = np.concatenate(c_preds)
        ct = np.concatenate(c_true)
        fp = np.concatenate(f_preds)
        ft = np.concatenate(f_true)
        facp = np.concatenate(fac_preds)
        fact = np.concatenate(fac_true)
        bp = np.concatenate(b_probs)
        bt = np.concatenate(b_true)
        ve = np.concatenate(v_errs)

        coarse_acc = float((cp == ct).mean())
        fine_acc = float((fp == ft).mean())
        facing_acc = float((facp == fact).mean())
        vel_mae = float(ve.mean())

        # Per-button F1 at threshold 0.5
        btn_f1: dict[str, float] = {}
        active_f1s: list[float] = []
        for bi, bname in enumerate(SNES12_NAMES):
            pred_on = bp[:, bi] >= 0.5
            true_on = bt[:, bi] >= 0.5
            tp = int((pred_on & true_on).sum())
            fp_c = int((pred_on & ~true_on).sum())
            fn_c = int((~pred_on & true_on).sum())
            f1 = (2.0 * tp) / max(1, 2 * tp + fp_c + fn_c)
            btn_f1[bname] = round(f1, 4)
            if true_on.sum() >= 50:
                active_f1s.append(f1)
        macro_btn_f1 = float(np.mean(active_f1s)) if active_f1s else 0.0
        score = coarse_acc + 0.6 * fine_acc + 0.5 * facing_acc + 0.8 * macro_btn_f1 - 0.05 * vel_mae

        pb_history.append({
            "epoch": ep,
            "train_loss": round(tr_loss / len(train_idx), 4),
            "coarse_acc": round(coarse_acc, 4),
            "fine_acc": round(fine_acc, 4),
            "facing_acc": round(facing_acc, 4),
            "macro_btn_f1": round(macro_btn_f1, 4),
            "vel_err_px": round(vel_mae, 3),
        })
        if score > best_pb_score:
            best_pb_score = score
            best_pb_state = {k: v.cpu() for k, v in pb_net.state_dict().items()}
            best_val_metrics = {
                "coarse_acc": round(coarse_acc, 4),
                "fine_acc": round(fine_acc, 4),
                "facing_acc": round(facing_acc, 4),
                "macro_btn_f1": round(macro_btn_f1, 4),
                "vel_err_px": round(vel_mae, 3),
                "button_f1": btn_f1,
            }
        print(
            f"[PoseBtn ep {ep:2d}/{pose_epochs}] loss={tr_loss/len(train_idx):.4f} "
            f"coarse={coarse_acc*100:.1f}% fine={fine_acc*100:.1f}% "
            f"face={facing_acc*100:.1f}% btn_f1={macro_btn_f1:.3f} vel={vel_mae:.2f}px",
            flush=True,
        )

    ckpt_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "sm_vod_classifier_v1",
        "device_trained": str(device),
        "pose_classes": list(POSE_CLASSES),
        "snes12_names": list(SNES12_NAMES),
        "top_fine_poses": [int(x) for x in top_fine],
        "locator_state": best_loc_state,
        "pose_btn_state": best_pb_state,
        "metrics": {
            "train_samples": int(len(train_idx)),
            "val_samples": int(len(val_idx)),
            "locator_val_mean_px": round(best_loc_err, 3),
            "locator_history": loc_history,
            "pose_btn_val": best_val_metrics,
            "pose_btn_history": pb_history,
            "elapsed_s": round(time.time() - t0, 2),
        },
    }
    torch.save(payload, ckpt_path)
    ckpt_path.with_suffix(".json").write_text(json.dumps(payload["metrics"], indent=2) + "\n")
    return payload["metrics"]


# ---------------------------------------------------------------------------
# Fast Batched Inference & Automatic Input-Display Offset Calibration
# ---------------------------------------------------------------------------

@dataclass
class ClipPredictions:
    sx: np.ndarray            # (T,) float32 screen X in [0..255]
    sy: np.ndarray            # (T,) float32 screen Y in [0..223]
    visible: np.ndarray       # (T,) float32 visibility prob
    pose_coarse: np.ndarray   # (T,) int32 class index in POSE_CLASSES
    pose_conf: np.ndarray     # (T,) float32 max softmax prob
    pose_fine: np.ndarray     # (T,) int32 raw WRAM pose code (-1 for other)
    facing: np.ndarray        # (T,) int32 (0=left, 1=right)
    button_probs: np.ndarray  # (T, 12) float32 SNES-12 probabilities
    vel_xy: np.ndarray        # (T, 2) float32 predicted pixel velocity (dx, dy)


class VodFrameClassifier:
    """Loaded two-stage GPU/CPU classifier for 256x224 Super Metroid clips."""

    def __init__(self, ckpt_path: Path = DEFAULT_CKPT_PATH, device: str | None = None) -> None:
        self.ckpt_path = Path(ckpt_path)
        self.device = torch.device(
            device if device else ("cuda" if torch.cuda.is_available() else "cpu")
        )
        ckpt = torch.load(self.ckpt_path, map_location=self.device, weights_only=False)
        self.top_fine_poses: list[int] = list(ckpt["top_fine_poses"])
        self.locator = SamusLocatorNet().to(self.device)
        self.locator.load_state_dict(ckpt["locator_state"])
        self.locator.eval()

        self.pose_net = PoseButtonNet(n_fine=len(self.top_fine_poses) + 1).to(self.device)
        self.pose_net.load_state_dict(ckpt["pose_btn_state"])
        self.pose_net.eval()

    @torch.no_grad()
    def predict_clip(self, frames_rgb: np.ndarray, batch_size: int = 128) -> ClipPredictions:
        """Run Stage A (locator) + Stage B (pose/buttons/vel) on ``(T, 224, 256, 3)`` uint8."""
        t_len = len(frames_rgb)
        assert t_len > 0 and frames_rgb.shape[1:] == (SNES_H, SNES_W, 3)

        # Resize playfield (y=32..224) to 96x128 once for all frames
        small = np.empty((t_len, LOC_H, LOC_W, 3), dtype=np.uint8)
        for i in range(t_len):
            small[i] = cv2.resize(
                frames_rgb[i, HUD_H:SNES_H], (LOC_W, LOC_H), interpolation=cv2.INTER_AREA
            )

        sx = np.zeros(t_len, dtype=np.float32)
        sy = np.zeros(t_len, dtype=np.float32)
        vis = np.zeros(t_len, dtype=np.float32)

        # Stage A batched
        for s in range(0, t_len, batch_size):
            e = min(t_len, s + batch_size)
            batch_list = []
            for i in range(s, e):
                i0 = max(0, i - 1)
                i2 = min(t_len - 1, i + 1)
                st3 = np.stack([small[i0], small[i], small[i2]], axis=0)
                batch_list.append(st3.transpose(0, 3, 1, 2).reshape(9, LOC_H, LOC_W))
            bx = torch.from_numpy(np.stack(batch_list, axis=0)).float().to(self.device) / 255.0
            _, xy_norm, vis_logit = self.locator(bx)
            xy_np = xy_norm.cpu().numpy()
            sx[s:e] = xy_np[:, 0] * SNES_W
            sy[s:e] = xy_np[:, 1] * PLAY_H + HUD_H
            vis[s:e] = torch.sigmoid(vis_logit).cpu().numpy()

        # Median-filter tiny 1-frame locator glitches (kernel 3) without hurting fast motion
        if t_len >= 5:
            sx_med = cv2.medianBlur(sx.reshape(1, -1), 3).reshape(-1)
            sy_med = cv2.medianBlur(sy.reshape(1, -1), 3).reshape(-1)
            jump_mask = np.hypot(sx - sx_med, sy - sy_med) > 22.0
            sx[jump_mask] = sx_med[jump_mask]
            sy[jump_mask] = sy_med[jump_mask]

        # Stage B batched
        pose_coarse = np.zeros(t_len, dtype=np.int32)
        pose_conf = np.zeros(t_len, dtype=np.float32)
        pose_fine = np.full(t_len, -1, dtype=np.int32)
        facing = np.zeros(t_len, dtype=np.int32)
        btn_probs = np.zeros((t_len, len(SNES12_NAMES)), dtype=np.float32)
        vel_xy = np.zeros((t_len, 2), dtype=np.float32)

        for s in range(0, t_len, batch_size):
            e = min(t_len, s + batch_size)
            t_batch = []
            w_batch = []
            for i in range(s, e):
                t5, w5 = [], []
                cx, cy = float(sx[i]), float(sy[i])
                for k in (-2, -1, 0, 1, 2):
                    j = min(t_len - 1, max(0, i + k))
                    tc, wc = _extract_samus_crops(frames_rgb[j], cx, cy)
                    t5.append(tc)
                    w5.append(wc)
                t_batch.append(np.stack(t5, axis=0).transpose(0, 3, 1, 2).reshape(15, CROP_SIZE, CROP_SIZE))
                w_batch.append(np.stack(w5, axis=0).transpose(0, 3, 1, 2).reshape(15, CROP_SIZE, CROP_SIZE))
            tx = torch.from_numpy(np.stack(t_batch, axis=0)).float().to(self.device) / 255.0
            wx = torch.from_numpy(np.stack(w_batch, axis=0)).float().to(self.device) / 255.0
            out = self.pose_net(tx, wx)
            cp = F.softmax(out["pose_coarse"], dim=1).cpu().numpy()
            pose_coarse[s:e] = cp.argmax(axis=1)
            pose_conf[s:e] = cp.max(axis=1)
            fp_idx = out["pose_fine"].argmax(dim=1).cpu().numpy()
            for bi, fi in enumerate(fp_idx):
                pose_fine[s + bi] = self.top_fine_poses[fi] if fi < len(self.top_fine_poses) else -1
            facing[s:e] = out["facing"].argmax(dim=1).cpu().numpy()
            btn_probs[s:e] = torch.sigmoid(out["buttons"]).cpu().numpy()
            vel_xy[s:e] = out["vel_xy"].cpu().numpy()

        return ClipPredictions(
            sx=sx,
            sy=sy,
            visible=vis,
            pose_coarse=pose_coarse,
            pose_conf=pose_conf,
            pose_fine=pose_fine,
            facing=facing,
            button_probs=btn_probs,
            vel_xy=vel_xy,
        )


def estimate_button_offset(
    pred_probs: np.ndarray,
    overlay_buttons: np.ndarray,
    *,
    max_lag: int = 15,
) -> dict[str, Any]:
    """Find integer frame lag ``delta`` aligning ``overlay[t + delta]`` to ``pred[t]``.

    Positive ``delta`` means the input display lags behind the game video
    (i.e. button pressed for game frame ``t`` appears in the overlay at ``t + delta``).
    Works across any of the 20+ online VODs regardless of OBS/capture latency.
    """
    n = min(len(pred_probs), len(overlay_buttons))
    if n < 2 * max_lag + 20:
        return {"best_lag": 0, "best_score": 0.0, "per_lag": {}, "per_button_f1": {}}

    p = pred_probs[:n].astype(np.float32)
    o = overlay_buttons[:n].astype(np.float32)

    scores: dict[int, float] = {}
    for lag in range(-max_lag, max_lag + 1):
        if lag >= 0:
            ps = p[: n - lag]
            os_ = o[lag:n]
        else:
            ps = p[-lag:n]
            os_ = o[: n + lag]
        num = 0.0
        den = 0.0
        for bidx, weight in OFFSET_SYNC_BUTTONS:
            a = ps[:, bidx]
            b = os_[:, bidx]
            sa = float(a.std())
            sb = float(b.std())
            if sa < 1e-4 or sb < 1e-4:
                continue
            corr = float(np.mean((a - a.mean()) * (b - b.mean())) / (sa * sb))
            num += weight * corr
            den += weight
        scores[lag] = round(num / den, 4) if den > 0 else 0.0

    best_lag = max(scores, key=lambda k: scores[k])
    best_score = scores[best_lag]

    # Compute per-button F1 and agreement at the optimal lag
    if best_lag >= 0:
        ps = p[: n - best_lag]
        os_ = o[best_lag:n]
    else:
        ps = p[-best_lag:n]
        os_ = o[: n + best_lag]

    per_btn: dict[str, dict[str, float]] = {}
    for bi, name in enumerate(SNES12_NAMES):
        pr_on = ps[:, bi] >= 0.5
        ov_on = os_[:, bi] >= 0.5
        tp = int((pr_on & ov_on).sum())
        fp = int((pr_on & ~ov_on).sum())
        fn = int((~pr_on & ov_on).sum())
        f1 = (2.0 * tp) / max(1, 2 * tp + fp + fn)
        acc = float((pr_on == ov_on).mean())
        per_btn[name] = {
            "f1": round(f1, 4),
            "acc": round(acc, 4),
            "overlay_duty": round(float(ov_on.mean()), 4),
            "pred_duty": round(float(pr_on.mean()), 4),
        }

    return {
        "best_lag": int(best_lag),
        "best_score": float(best_score),
        "lag_zero_score": float(scores.get(0, 0.0)),
        "per_lag": {str(k): v for k, v in scores.items()},
        "per_button": per_btn,
    }


def shift_buttons(buttons: np.ndarray, lag: int) -> np.ndarray:
    """Shift overlay buttons by ``lag`` so ``out[t] = buttons[t + lag]`` (clamped at ends)."""
    if lag == 0 or len(buttons) == 0:
        return buttons.copy()
    n = len(buttons)
    idx = np.clip(np.arange(n) + lag, 0, n - 1)
    return buttons[idx].copy()
