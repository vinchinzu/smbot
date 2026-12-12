"""Compile, benchmark, and record live gameplay from directly-written NN weights.

Usage:
    QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \\
      uv run python -m super_metroid.direct_weights.demo --record
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch

from retro_harness.env import make_env, read_state_bytes
from super_metroid.direct_weights.circuit_compiler import (
    HIDDEN_NAMES,
    SNES12_NAMES,
    load_reactive_weights,
    save_reactive_weights,
)
from super_metroid.direct_weights.env_bridge import (
    CERES_OUTBOUND_ROUTE,
    CRATERIA_OPENING_ROUTE,
    build_reactive_observation,
)
from super_metroid.direct_weights.vod_weight_compiler import (
    VodSegmentSpec,
    compile_vod_hopfield_weights,
    load_vod_hopfield_weights,
    save_vod_hopfield_weights,
)
from super_metroid.paths import GAME_DIR
from super_metroid.ram import GS_ORDINARY, parse_env_state

DEFAULT_MODEL_DIR = GAME_DIR / "models" / "direct_weights"
DEFAULT_STATE_DIR = (
    GAME_DIR
    / "custom_integrations"
    / "SuperMetroid-Snes"
    / "scratch"
    / "prkd_v4_rows_chain_ridley_finish"
)
DEFAULT_VIDEO_OUT = GAME_DIR / "recordings" / "review" / "direct_weights_demo.mp4"

DEFAULT_VOD_SEGMENTS: tuple[VodSegmentSpec, ...] = (
    VodSegmentSpec(
        "dbDYK6db_uo",
        start_s=16.0,
        duration_s=23.0,
        button_lag_frames=0,
        label="ShinyZeni 40:36 WR#2 (dbDYK6db_uo)",
    ),
    VodSegmentSpec(
        "GigbkkRLxFM",
        start_s=15.0,
        duration_s=25.0,
        button_lag_frames=0,
        label="ShinyZeni 40:37 #54 (GigbkkRLxFM)",
    ),
    VodSegmentSpec(
        "k_YR4THHWxE",
        start_s=15.0,
        duration_s=25.0,
        button_lag_frames=0,
        label="ShinyZeni 40:52 #92 (k_YR4THHWxE)",
    ),
)

# Video canvas layout: 2x scaled SNES (512x448) + 320px neural telemetry sidebar = 832x448
CANVAS_W = 832
CANVAS_H = 448
GAME_W = 512
GAME_H = 448


def _render_frame(
    rgb: np.ndarray,
    *,
    title: str,
    subtitle: str,
    room_label: str,
    frame_idx: int,
    buttons: np.ndarray,
    meters: list[tuple[str, float]],
    active_tags: list[str],
) -> np.ndarray:
    """Compose a 832×448 BGR frame: 2x SNES feed + live neural-circuit sidebar."""
    canvas = np.zeros((CANVAS_H, CANVAS_W, 3), dtype=np.uint8)
    canvas[:, GAME_W:] = (22, 24, 30)

    # Left: 2x nearest-neighbor SNES feed (RGB -> BGR)
    game_bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    canvas[:, :GAME_W] = cv2.resize(
        game_bgr, (GAME_W, GAME_H), interpolation=cv2.INTER_NEAREST
    )
    cv2.line(canvas, (GAME_W, 0), (GAME_W, CANVAS_H), (70, 90, 120), 2)

    sx = GAME_W + 14
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(canvas, title, (sx, 26), font, 0.54, (90, 235, 160), 1, cv2.LINE_AA)
    cv2.putText(canvas, subtitle, (sx, 46), font, 0.39, (180, 195, 215), 1, cv2.LINE_AA)
    cv2.putText(
        canvas,
        f"Room: {room_label}",
        (sx, 72),
        font,
        0.44,
        (240, 240, 250),
        1,
        cv2.LINE_AA,
    )
    cv2.putText(
        canvas,
        f"Frame: {frame_idx:5d} ({frame_idx / 60.0:5.1f}s) | 0 backprop steps",
        (sx, 92),
        font,
        0.38,
        (160, 180, 200),
        1,
        cv2.LINE_AA,
    )

    # Neural meters (oscillators / attention confidence / hidden state)
    y = 118
    cv2.putText(canvas, "LIVE NEURAL STATE", (sx, y), font, 0.42, (120, 200, 255), 1, cv2.LINE_AA)
    y += 14
    bar_w = 175
    for name, val in meters[:8]:
        v = float(max(0.0, min(1.0, val)))
        cv2.putText(canvas, f"{name:12s}", (sx, y + 11), font, 0.37, (210, 215, 225), 1, cv2.LINE_AA)
        bx = sx + 102
        cv2.rectangle(canvas, (bx, y + 2), (bx + bar_w, y + 13), (50, 56, 68), -1)
        fill = int(round(bar_w * v))
        color = (70, 225, 130) if v > 0.45 else (70, 150, 230)
        if fill > 0:
            cv2.rectangle(canvas, (bx, y + 2), (bx + fill, y + 13), color, -1)
        y += 18

    # Active Layer-2 rule gates / top memory tags
    y += 10
    cv2.putText(canvas, "ACTIVE CIRCUIT / ATTENTION", (sx, y), font, 0.42, (120, 200, 255), 1, cv2.LINE_AA)
    y += 16
    for tag in active_tags[:5]:
        cv2.putText(canvas, f"> {tag[:34]}", (sx, y), font, 0.37, (255, 220, 120), 1, cv2.LINE_AA)
        y += 15

    # Bottom: 12 SNES buttons grid
    by = 372
    cv2.putText(canvas, "SNES-12 NEURAL OUTPUT", (sx, by), font, 0.42, (120, 200, 255), 1, cv2.LINE_AA)
    by += 10
    for i, name in enumerate(SNES12_NAMES):
        col = i % 6
        row = i // 6
        rx = sx + col * 49
        ry = by + row * 28
        on = bool(buttons[i])
        bg = (45, 200, 95) if on else (42, 46, 56)
        fg = (15, 20, 15) if on else (140, 150, 165)
        cv2.rectangle(canvas, (rx, ry), (rx + 45, ry + 22), bg, -1)
        cv2.rectangle(canvas, (rx, ry), (rx + 45, ry + 22), (80, 92, 110), 1)
        cv2.putText(canvas, name[:5], (rx + 4, ry + 15), font, 0.35, fg, 1, cv2.LINE_AA)

    return canvas


def record_demo_video(
    out_path: Path = DEFAULT_VIDEO_OUT,
    model_dir: Path = DEFAULT_MODEL_DIR,
) -> dict[str, Any]:
    """Compile weights, run BOTH direct-weight neural nets in stable-retro, record MP4."""
    torch.set_num_threads(1)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    reactive_pt = model_dir / "reactive_circuit_net.pt"
    vod_pt = model_dir / "vod_hopfield_ceres.pt"

    # Compile & persist both checkpoints fresh (zero backprop)
    save_reactive_weights(reactive_pt)
    net_r, meta_r = load_reactive_weights(reactive_pt)
    l2_names = {v: k for k, v in meta_r["layer2_neurons"].items()}

    if vod_pt.exists():
        net_v, meta_v = load_vod_hopfield_weights(vod_pt)
    else:
        net_v, meta_v = compile_vod_hopfield_weights(
            DEFAULT_VOD_SEGMENTS, beta=300.0, gamma=12.0, stride=1, motion_gap=3
        )
        save_vod_hopfield_weights(vod_pt, net_v, meta_v)
        net_v, meta_v = load_vod_hopfield_weights(vod_pt)

    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{CANVAS_W}x{CANVAS_H}",
        "-r",
        "60",
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None

    env = make_env("SuperMetroid-Snes", "NONE", GAME_DIR, render_mode="rgb_array")
    env.reset()
    report: dict[str, Any] = {"video": str(out_path), "parts": {}}

    # --- PART 1: VodHopfieldVisualNet (Pure Pixels Only, 0 RAM, 3 ShinyZeni VODs) ---
    env.em.set_state(read_state_bytes(DEFAULT_STATE_DIR / "v4_row_002_entry.state"))
    rgb0, _, _, _, _ = env.step(np.zeros(12, dtype=np.int8))
    hist = [rgb0.copy() for _ in range(4)]
    vod_rooms = ["0xDF8D"]
    vod_room_names = {
        0xDF8D: "Falling Tile Room",
        0xDFD7: "Magnet Stairs Room",
        0xE021: "Dead Scientist Room",
        0xE06B: "58 Escape",
        0xE0B5: "Ceres Ridley Room",
    }
    vod_frames = 0
    with torch.no_grad():
        for f in range(1500):
            cur_t = torch.from_numpy(hist[-1]).permute(2, 0, 1).unsqueeze(0).float() / 255.0
            prv_t = torch.from_numpy(hist[0]).permute(2, 0, 1).unsqueeze(0).float() / 255.0
            probs, attn = net_v(cur_t, prv_t)
            action = (probs[0].numpy() > 0.5).astype(np.int8)
            rgb, _, _, _, _ = env.step(action)
            hist.pop(0)
            hist.append(rgb.copy())
            vod_frames += 1

            st = parse_env_state(env, frame=vod_frames, mode="nav")
            rid = int(st.room_id)
            if f"0x{rid:04X}" != vod_rooms[-1]:
                vod_rooms.append(f"0x{rid:04X}")

            top_val, top_idx = torch.topk(attn[0], k=3)
            p_np = probs[0].numpy()
            meters = [
                ("top1_attn", float(top_val[0])),
                ("top3_mass", float(top_val.sum())),
                ("btn_Right", float(p_np[7])),
                ("btn_DashB", float(p_np[0])),
                ("btn_JumpA", float(p_np[8])),
                ("btn_ShootX", float(p_np[9])),
            ]
            tags = [
                f"VOD mem #{int(top_idx[0])} (p={float(top_val[0]):.2f})",
                f"VOD mem #{int(top_idx[1])} (p={float(top_val[1]):.2f})",
                "Input: RAW 256x224 RGB ONLY",
                "RAM reads: 0 | Training: 0",
                f"Sources: 3 ShinyZeni 40:xx VODs",
            ]
            frame_bgr = _render_frame(
                rgb,
                title="VodHopfieldVisualNet (Pixels Only)",
                subtitle=f"M={meta_v['num_memories']} memories | Direct VOD Weights",
                room_label=vod_room_names.get(rid, f"0x{rid:04X}"),
                frame_idx=vod_frames,
                buttons=action,
                meters=meters,
                active_tags=tags,
            )
            proc.stdin.write(frame_bgr.tobytes())
            if rid == 0xE0B5:
                # Hold 60 frames in Ridley room so viewer sees the clear!
                for _ in range(60):
                    proc.stdin.write(frame_bgr.tobytes())
                break

    report["parts"]["vod_hopfield_ceres"] = {
        "frames": vod_frames,
        "rooms": vod_rooms,
        "cleared_all_4": vod_rooms[-1] == "0xE0B5",
    }

    # --- PART 2: DirectWeightReactiveNet (936 hand-written weights, 8 Crateria rooms!) ---
    env.em.set_state(read_state_bytes(DEFAULT_STATE_DIR / "v4_row_012_entry.state"))
    h = net_r.init_hidden(1)
    reactive_results = []
    gframe = 0
    with torch.no_grad():
        for obj in CRATERIA_OPENING_ROUTE:
            rframes = 0
            cleared = False
            for _ in range(3600):
                grid, scalars, st = build_reactive_observation(env, obj, frame=gframe)
                probs, h, l1, l2 = net_r(grid, scalars, h)
                action = (probs[0].numpy() > 0.5).astype(np.int8)
                rgb, _, _, _, _ = env.step(action)
                rframes += 1
                gframe += 1

                h_np = h[0].numpy()
                l2_np = l2[0].numpy()
                active_l2 = [
                    l2_names[i]
                    for i in np.argsort(-l2_np)[:5]
                    if l2_np[i] > 0.5 and i in l2_names
                ]
                meters = [
                    ("shoot_osc", float(h_np[0])),
                    ("down_osc", float(h_np[1])),
                    ("up_osc", float(h_np[2])),
                    ("jump_cd", float(h_np[3])),
                    ("stuck_int", float(h_np[5])),
                    ("unstuck_t", float(h_np[6])),
                    ("dir_x_abs", abs(float(scalars[0, 0]))),
                    ("dir_y_abs", abs(float(scalars[0, 1]))),
                ]
                frame_bgr = _render_frame(
                    rgb,
                    title="DirectWeightReactiveNet (Hand-Written)",
                    subtitle=f"{meta_r['nonzero_parameters']} nonzero weights | 143 KB",
                    room_label=f"{obj.name} (HP {int(st.health)})",
                    frame_idx=gframe,
                    buttons=action,
                    meters=meters,
                    active_tags=active_l2 or ["(coasting / transition)"],
                )
                # Write every 2nd frame for Crateria (2x speed so 8 rooms = ~75s crisp watch!)
                if gframe % 2 == 0:
                    proc.stdin.write(frame_bgr.tobytes())

                st_after = parse_env_state(env, frame=gframe, mode="nav")
                if obj.next_room_id is not None and int(st_after.room_id) == obj.next_room_id:
                    for _ in range(220):
                        if (
                            int(st_after.game_state) == GS_ORDINARY
                            and int(st_after.door_transition) == 0
                        ):
                            break
                        rgb, _, _, _, _ = env.step(action)
                        rframes += 1
                        gframe += 1
                        if gframe % 2 == 0:
                            frame_bgr = _render_frame(
                                rgb,
                                title="DirectWeightReactiveNet (Hand-Written)",
                                subtitle=f"{meta_r['nonzero_parameters']} nonzero weights | 143 KB",
                                room_label=f"{obj.name} -> next",
                                frame_idx=gframe,
                                buttons=action,
                                meters=meters,
                                active_tags=["door_transition"],
                            )
                            proc.stdin.write(frame_bgr.tobytes())
                        st_after = parse_env_state(env, frame=gframe, mode="nav")
                    cleared = True
                    break

            st_end = parse_env_state(env, frame=gframe, mode="nav")
            reactive_results.append(
                {
                    "room": obj.name,
                    "cleared": cleared,
                    "frames": rframes,
                    "health": int(st_end.health),
                    "items": hex(int(st_end.collected_items)),
                    "missiles": int(st_end.missiles),
                }
            )
            if not cleared:
                break

    report["parts"]["reactive_crateria_8rooms"] = reactive_results
    env.close()
    proc.stdin.close()
    proc.wait()
    report["video_size_mb"] = round(out_path.stat().st_size / (1024 * 1024), 2)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Direct-weight neural network bot demo.")
    parser.add_argument("--record", action="store_true", help="Record annotated MP4 demo.")
    parser.add_argument("--out", type=Path, default=DEFAULT_VIDEO_OUT)
    args = parser.parse_args()

    t0 = time.time()
    if args.record:
        rep = record_demo_video(out_path=args.out)
        print(json.dumps(rep, indent=2))
        print(f"Done in {time.time() - t0:.1f}s")
    else:
        meta = save_reactive_weights(DEFAULT_MODEL_DIR / "reactive_circuit_net.pt")
        print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
