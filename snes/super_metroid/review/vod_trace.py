"""Path tracer and room comparator for ShinyZeni PRKD WR videos vs our bot.

Pipeline:
  1. ``focus``: Find all PRKD rooms where our run is >10% slower than Zeni WR,
     grouped by RNG window (W0..W7) and room type (boss/farm/movement).
  2. ``dataset`` / ``train``: Generate ground-truth emulator clips and train the
     two-stage GPU classifier (SamusLocatorNet + PoseButtonNet).
  3. ``calibrate-offset``: Automatically measure the integer frame offset (lag)
     between a VOD's input display and game feed (handles arbitrary offsets
     across the 20+ online Zeni videos).
  4. ``trace``: Trace Samus's room-coordinate path (x, y), distance, pose, and
     buttons across downloaded Zeni VODs, compare against our bot's replay on
     the exact same room mosaic, export beam-search guide polylines, and render
     visual comparison overlays.

CLI:
    uv run python -m super_metroid.review.vod_trace focus
    uv run python -m super_metroid.review.vod_trace dataset
    uv run python -m super_metroid.review.vod_trace train
    uv run python -m super_metroid.review.vod_trace calibrate-offset --vod dbDYK6db_uo
    uv run python -m super_metroid.review.vod_trace trace --vod dbDYK6db_uo --top 15
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from super_metroid.map_viewer.coords import load_room_index
from super_metroid.paths import GAME_DIR
from super_metroid.review.vod_model import (
    DEFAULT_CKPT_PATH,
    DEFAULT_DATASET_PATH,
    DEFAULT_PRKD_STEM,
    DEFAULT_STATE_DIR,
    HUD_H,
    PLAY_H,
    POSE_CLASSES,
    SNES12_NAMES,
    SNES_H,
    SNES_W,
    ClipPredictions,
    VodFrameClassifier,
    estimate_button_offset,
    generate_training_dataset,
    map_coarse_pose,
    shift_buttons,
    train_models,
)

# ---------------------------------------------------------------------------
# Paths, RNG windows, and known VOD defaults
# ---------------------------------------------------------------------------

YT_REF_DIR = GAME_DIR / "refs" / "yt_reference"
PRKD_ROUTE_JSON = GAME_DIR / "docs" / "routes" / "prkd_route.json"
VOD2_SPLITS_JSON = YT_REF_DIR / "dbDYK6db_uo" / "dataset" / "room_splits.json"
ZENI_OCR_CSV = GAME_DIR / "docs" / "research" / "zeni_room_times_combined.csv"
DEFAULT_OUT_DIR = GAME_DIR / "recordings" / "review" / "vod_traces"

DEFAULT_V5_STEM = (
    GAME_DIR / "recordings" / "speed_benchmarks" / "prkd_v5" / "prkd_v5_w4_escape_first_clean"
)

WINDOW_RANGES: tuple[tuple[int, int, str], ...] = (
    (1, 11, "W0"),
    (12, 27, "W1"),
    (28, 53, "W2"),
    (54, 122, "W3"),
    (123, 142, "W4"),
    (143, 163, "W5"),
    (164, 195, "W6"),
    (196, 202, "W7"),
)

# Known farm/detour rows in our current PRKD builds
KNOWN_FARM_DETOUR_ROWS = frozenset({82, 178, 192})

# Calibrated 256x224 SNES game viewport boxes (x, y, w, h) for downloaded VODs
KNOWN_VOD_CONFIGS: dict[str, dict[str, Any]] = {
    "dbDYK6db_uo": {
        "label": "ShinyZeni 40:36.63 (#2 Best Ever)",
        "video_rel": "video/dbDYK6db_uo.mp4",
        "fps": 60.0,
        "resolution": [1920, 1080],
        "game_box": [326, 32, 1271, 978],
        "button_mode": "npz_preextracted",
        "buttons_rel": "inputs/buttons_60fps.npz",
        "splits_mode": "room_splits_json",
        "splits_rel": "dataset/room_splits.json",
    },
    "NmMx9s-77Qo": {
        "label": "ShinyZeni 40:22.01 (WR)",
        "video_rel": "video/NmMx9s-77Qo.mp4",
        "fps": 60.0,
        "resolution": [1280, 720],
        "game_box": [201, 0, 880, 661],
        "button_mode": "piano_roll_720p",
        "piano_roll": {
            "crop_box": [1088, 250, 184, 172],
            "xs_rel": [4, 20, 36, 52, 67, 83, 99, 115, 131, 147, 163, 178],
            "thresholds": [120, 120, 120, 120, 70, 120, 42, 42, 100, 100, 80, 60],
            # Runner strip order: Up Lf Dn Rt A B X Y L R SL ST
            # Runner bindings: B=Jump(A), A=Dash(B), Y=Shoot(X), X=ItemSel(Sel), Sel=ItemCancel(Y)
            "to_snes12": {0: 4, 1: 6, 2: 5, 3: 7, 4: 0, 5: 8, 6: 2, 7: 9, 8: 10, 9: 11, 10: 1, 11: 3},
            "scroll_px_per_frame": 4.58,
            "y0_rel": 168,
        },
        "splits_mode": "prkd_route_json",
    },
}


def _window_for_row(row: int) -> str:
    for lo, hi, label in WINDOW_RANGES:
        if lo <= row <= hi:
            return label
    return "W?"


def _default_our_stem() -> Path:
    if DEFAULT_V5_STEM.with_suffix(".json").is_file():
        return DEFAULT_V5_STEM
    return DEFAULT_PRKD_STEM


# ---------------------------------------------------------------------------
# 1. Focus-room discovery (>10% diff vs Zeni WR)
# ---------------------------------------------------------------------------

def find_focus_rooms(
    *,
    stem: Path | None = None,
    min_pct: float = 0.10,
    include_faster: bool = False,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    """Compare all 202 PRKD rooms against ShinyZeni WR and flag >min_pct diff rooms."""
    stem = stem or _default_our_stem()
    our_rep = json.loads(stem.with_suffix(".json").read_text())
    our_rows = our_rep["rows"][1:]  # skip row 0 (power-on -> Ceres control)
    vod2 = json.loads(VOD2_SPLITS_JSON.read_text())["rooms"]
    route = json.loads(PRKD_ROUTE_JSON.read_text())["legs"]
    assert len(our_rows) == 202 and len(vod2) == 202 and len(route) == 202

    # Optional cached telemetry for exact gs==8 play frames (excluding door fades)
    play_frames_by_row: dict[int, int] = {}
    telem_path = GAME_DIR / "recordings" / "review" / stem.name / "telemetry.npz"
    if telem_path.is_file():
        td = np.load(telem_path)
        gs = td["gs"]
        cursor = int(our_rep["rows"][0]["frames"])
        for i, r in enumerate(our_rows):
            nf = int(r["frames"])
            seg_gs = gs[cursor : min(len(gs), cursor + nf)]
            play_frames_by_row[i + 1] = int((seg_gs == 8).sum())
            cursor += nf

    # Optional #54 / #92 Zeni OCR room times (additional online VOD reference)
    extra_zeni_best: dict[int, int] = {}
    if ZENI_OCR_CSV.is_file():
        with ZENI_OCR_CSV.open() as f:
            for idx, row in enumerate(csv.DictReader(f), 1):
                if idx <= 202 and row.get("best_s"):
                    extra_zeni_best[idx] = int(round(float(row["best_s"]) * 60.0))

    all_rooms: list[dict[str, Any]] = []
    focus_rooms: list[dict[str, Any]] = []

    for i in range(202):
        row_num = i + 1
        pr = our_rows[i]
        vr = vod2[i]
        rl = route[i]

        ours_e2e = int(pr["frames"])
        ours_play = play_frames_by_row.get(row_num)
        if i < 201:
            zeni2_e2e = int(round((vod2[i + 1]["vod_enter_s"] - vr["vod_enter_s"]) * 60.0))
        else:
            zeni2_e2e = int(round((vr["vod_exit_s"] - vr["vod_enter_s"]) * 60.0))
        zeni2_rta = int(vr["rta_frames"])
        zeni1_rta = int(round(float(rl["vod_rta_s"]) * 60.0)) if rl.get("vod_rta_s") else zeni2_rta
        zeni_best_rta = min(zeni2_rta, zeni1_rta)

        diff_e2e = ours_e2e - zeni2_e2e
        pct_e2e = diff_e2e / max(1, zeni2_e2e)
        pct_play = (
            (ours_play - zeni_best_rta) / max(1, zeni_best_rta)
            if ours_play is not None
            else None
        )

        boss = rl.get("boss")
        if boss:
            category = "boss"
        elif row_num in KNOWN_FARM_DETOUR_ROWS:
            category = "farm_detour"
        elif zeni2_e2e <= 700:
            category = "movement_short"
        else:
            category = "movement_long"

        is_focus = (abs(pct_e2e) > min_pct) if include_faster else (pct_e2e > min_pct)
        rec = {
            "row": row_num,
            "leg_index": i,
            "window": _window_for_row(row_num),
            "segment": vr["split_id"],
            "room_id": pr["room"],
            "to_room": pr["to_room"] or "Ship",
            "name": pr["name"],
            "area": rl.get("area", ""),
            "category": category,
            "boss": boss,
            "ours_e2e_f": ours_e2e,
            "ours_play_f": ours_play,
            "zeni2_e2e_f": zeni2_e2e,
            "zeni2_rta_f": zeni2_rta,
            "zeni1_rta_f": zeni1_rta,
            "zeni_best_rta_f": zeni_best_rta,
            "zeni54_92_best_rta_f": extra_zeni_best.get(row_num),
            "diff_e2e_f": diff_e2e,
            "diff_e2e_s": round(diff_e2e / 60.0, 2),
            "pct_diff_e2e": round(pct_e2e * 100.0, 2),
            "pct_diff_play": round(pct_play * 100.0, 2) if pct_play is not None else None,
            "is_focus": is_focus,
            "vod2_enter_frame": int(vr["vod_enter_frame"]),
            "vod2_exit_frame": int(vr["vod_exit_frame"]),
            "vod1_exit_s": float(rl["vod_exit_s"]),
            "vod1_rta_s": float(rl["vod_rta_s"]),
            "technique_note": rl.get("technique_note", ""),
        }
        all_rooms.append(rec)
        if is_focus:
            focus_rooms.append(rec)

    focus_ranked = sorted(focus_rooms, key=lambda r: -r["diff_e2e_f"])
    by_cat: dict[str, dict[str, Any]] = {}
    for r in focus_ranked:
        c = by_cat.setdefault(r["category"], {"count": 0, "loss_f": 0, "loss_s": 0.0})
        c["count"] += 1
        c["loss_f"] += r["diff_e2e_f"]
        c["loss_s"] = round(c["loss_f"] / 60.0, 2)

    by_win: dict[str, dict[str, Any]] = {}
    for r in focus_ranked:
        w = by_win.setdefault(r["window"], {"count": 0, "loss_f": 0, "loss_s": 0.0})
        w["count"] += 1
        w["loss_f"] += r["diff_e2e_f"]
        w["loss_s"] = round(w["loss_f"] / 60.0, 2)

    tot_ours = sum(r["ours_e2e_f"] for r in all_rooms)
    tot_zeni2 = sum(r["zeni2_e2e_f"] for r in all_rooms)
    tot_focus_loss = sum(r["diff_e2e_f"] for r in focus_ranked)

    report = {
        "our_stem": str(stem),
        "min_pct_threshold": min_pct * 100.0,
        "include_faster": include_faster,
        "total_rooms": len(all_rooms),
        "ours_total_e2e_f": tot_ours,
        "zeni2_total_e2e_f": tot_zeni2,
        "total_gap_f": tot_ours - tot_zeni2,
        "total_gap_s": round((tot_ours - tot_zeni2) / 60.0, 2),
        "focus_count": len(focus_ranked),
        "focus_loss_f": tot_focus_loss,
        "focus_loss_s": round(tot_focus_loss / 60.0, 2),
        "focus_share_of_gap_pct": round(100.0 * tot_focus_loss / max(1, tot_ours - tot_zeni2), 2),
        "by_category": by_cat,
        "by_window": by_win,
        "focus_rooms": focus_ranked,
        "all_rooms": all_rooms,
    }

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "focus_rooms.json").write_text(json.dumps(report, indent=2) + "\n")
        csv_fields = [
            "row", "window", "room_id", "name", "category", "ours_e2e_f", "zeni2_e2e_f",
            "diff_e2e_f", "diff_e2e_s", "pct_diff_e2e", "ours_play_f", "zeni2_rta_f",
            "zeni1_rta_f", "pct_diff_play", "technique_note",
        ]
        with (out_dir / "focus_rooms.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=csv_fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(focus_ranked)

        md = [
            f"# PRKD Focus Rooms (> {min_pct*100:.0f}% slower than ShinyZeni WR)",
            "",
            f"- **Our run:** `{stem.name}` (`{tot_ours:,}f`, {tot_ours/60/60:.2f} min)",
            f"- **Zeni #2 (`dbDYK6db_uo`):** `{tot_zeni2:,}f` (40:36.63 LiveSplit)",
            f"- **Total gap:** `+{tot_ours - tot_zeni2:,}f` (`+{(tot_ours - tot_zeni2)/60:.1f}s`)",
            f"- **Focus rooms (>{min_pct*100:.0f}% diff):** **{len(focus_ranked)} / 202 rooms** = **`+{tot_focus_loss:,}f`** (`+{tot_focus_loss/60:.1f}s`, **{report['focus_share_of_gap_pct']:.1f}%** of total gap)",
            "",
            "## Breakdown by Category",
            "",
            "| Category | Rooms | Loss (f) | Loss (s) |",
            "|---|---:|---:|---:|",
        ]
        for cat, st in sorted(by_cat.items(), key=lambda kv: -kv[1]["loss_f"]):
            md.append(f"| `{cat}` | {st['count']} | +{st['loss_f']:,} | +{st['loss_s']:.1f}s |")
        md.extend([
            "",
            "## Top Focus Rooms (Ranked by Frames Lost)",
            "",
            "| Rank | Row | Win | Room | Cat | Ours | Zeni2 | Diff | % Diff | Zeni1 RTA | Note |",
            "|---:|---:|---|---|---|---:|---:|---:|---:|---:|---|",
        ])
        for rank, r in enumerate(focus_ranked, 1):
            md.append(
                f"| {rank} | R{r['row']:03d} | {r['window']} | {r['name']} (`{r['room_id']}`) | "
                f"`{r['category']}` | {r['ours_e2e_f']}f | {r['zeni2_e2e_f']}f | "
                f"+{r['diff_e2e_f']}f | +{r['pct_diff_e2e']:.1f}% | {r['zeni1_rta_f']}f | {r['technique_note']} |"
            )
        (out_dir / "focus_rooms.md").write_text("\n".join(md) + "\n")

    return report


# ---------------------------------------------------------------------------
# 2. Universal VOD Adapter (dbDYK6db_uo, NmMx9s-77Qo, + future online VODs)
# ---------------------------------------------------------------------------

@dataclass
class VodSource:
    video_id: str
    label: str
    video_path: Path
    fps: float
    game_box: tuple[int, int, int, int]  # (x, y, w, h)
    config: dict[str, Any]
    _buttons_cache: np.ndarray | None = None
    _splits_cache: list[dict[str, Any]] | None = None
    _aligned_splits: dict[int, dict[str, Any]] | None = None

    def load_splits(self) -> list[dict[str, Any]]:
        if self._splits_cache is not None:
            return self._splits_cache
        mode = self.config.get("splits_mode", "room_splits_json")
        if mode == "room_splits_json":
            sp_path = self.video_path.parents[1] / self.config["splits_rel"]
            rooms = json.loads(sp_path.read_text())["rooms"]
            self._splits_cache = rooms
            return rooms
        if mode == "prkd_route_json":
            legs = json.loads(PRKD_ROUTE_JSON.read_text())["legs"]
            out = []
            for lg in legs:
                ex = float(lg["vod_exit_s"])
                rta = float(lg["vod_rta_s"])
                ent = max(0.0, ex - rta)
                out.append({
                    "leg_index": int(lg["leg_index"]),
                    "from_room": lg["from_room"],
                    "from_name": lg["from_name"],
                    "vod_enter_s": ent,
                    "vod_exit_s": ex,
                    "vod_enter_frame": int(round(ent * self.fps)),
                    "vod_exit_frame": int(round(ex * self.fps)),
                    "rta_frames": int(round(rta * self.fps)),
                })
            self._splits_cache = out
            return out
        raise ValueError(f"Unsupported splits_mode: {mode}")

    def aligned_splits(self) -> dict[int, dict[str, Any]]:
        """Map project rows to VOD visits, allowing omissions and extra visits."""
        if self._aligned_splits is None:
            aligned = {}
            explicit = self.config.get("room_alignment") == "prkd_row"
            for sp in self.load_splits():
                row = sp.get("prkd_row") if explicit else int(sp["leg_index"]) + 1
                if row is None:
                    continue
                if row < 1 or row in aligned:
                    raise ValueError(f"Invalid or duplicate PRKD row {row} in {self.video_id}")
                aligned[row] = sp
            self._aligned_splits = aligned
        return self._aligned_splits

    def room_window_frames(self, row_num: int) -> tuple[int, int]:
        """Return the video frame window aligned with a 1-indexed PRKD row."""
        sp = self.aligned_splits().get(row_num)
        if sp is None:
            raise ValueError(f"PRKD row {row_num} has no aligned visit in {self.video_id}")
        return int(sp["vod_enter_frame"]), int(sp["vod_exit_frame"])

    def extract_game_clip(
        self,
        start_frame: int,
        end_frame: int,
        *,
        pad_before: int = 0,
        pad_after: int = 0,
    ) -> tuple[np.ndarray, int]:
        """Decode ``[start_frame - pad_before .. end_frame + pad_after)`` as 256x224 RGB."""
        f0 = max(0, int(start_frame) - pad_before)
        f1 = max(f0 + 1, int(end_frame) + pad_after)
        n_frames = f1 - f0
        gx, gy, gw, gh = self.game_box
        t_start = f0 / self.fps
        cmd = [
            "ffmpeg", "-v", "error",
            "-ss", f"{t_start:.6f}",
            "-i", str(self.video_path),
            "-frames:v", str(n_frames),
            "-vf", f"crop={gw}:{gh}:{gx}:{gy},scale={SNES_W}:{SNES_H}:flags=area",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ]
        raw = subprocess.check_output(cmd)
        actual = len(raw) // (SNES_H * SNES_W * 3)
        arr = np.frombuffer(raw[: actual * SNES_H * SNES_W * 3], dtype=np.uint8)
        return arr.reshape(actual, SNES_H, SNES_W, 3).copy(), f0

    def extract_overlay_buttons(self, f0: int, n_frames: int) -> np.ndarray | None:
        """Return vanilla SNES-12 uint8 ``(n_frames, 12)`` buttons starting at ``f0``."""
        mode = self.config.get("button_mode", "none")
        if mode == "npz_preextracted":
            if self._buttons_cache is None:
                p = self.video_path.parents[1] / self.config["buttons_rel"]
                if not p.is_file():
                    return None
                self._buttons_cache = np.load(p)["harness_buttons"].astype(np.uint8)
            end = min(len(self._buttons_cache), f0 + n_frames)
            out = np.zeros((n_frames, 12), dtype=np.uint8)
            avail = max(0, end - f0)
            if avail > 0:
                out[:avail] = self._buttons_cache[f0 : f0 + avail]
            return out

        if mode == "piano_roll_720p":
            pr = self.config["piano_roll"]
            cx, cy, cw, ch = pr["crop_box"]
            t_start = f0 / self.fps
            extra = 16  # lookahead frames for majority vote along scrolling strip
            cmd = [
                "ffmpeg", "-v", "error",
                "-ss", f"{t_start:.6f}",
                "-i", str(self.video_path),
                "-frames:v", str(n_frames + extra),
                "-vf", f"crop={cw}:{ch}:{cx}:{cy}",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            ]
            raw = subprocess.check_output(cmd)
            actual = len(raw) // (ch * cw * 3)
            if actual < 4:
                return None
            strip = np.frombuffer(raw[: actual * ch * cw * 3], np.uint8).reshape(actual, ch, cw, 3)
            xs = pr["xs_rel"]
            th = np.asarray(pr["thresholds"], dtype=np.float32)
            speed = float(pr["scroll_px_per_frame"])
            y0 = float(pr["y0_rel"])
            # Peak RGB channel across 3-px column width
            cols = np.stack(
                [strip[:, :, max(0, x - 1) : min(cw, x + 2)].mean(axis=2).max(axis=2) for x in xs],
                axis=2,
            )  # (actual, ch, 12)
            raw_on = np.zeros((n_frames, 12), dtype=np.uint8)
            for t in range(min(n_frames, actual)):
                votes = []
                for lag in range(2, 13):
                    if t + lag >= actual:
                        break
                    row_y = int(round(y0 - speed * lag))
                    if 0 <= row_y < ch:
                        votes.append(cols[t + lag, row_y] > th)
                if votes:
                    raw_on[t] = (np.mean(votes, axis=0) > 0.5).astype(np.uint8)
                else:
                    raw_on[t] = (cols[t, min(ch - 1, int(y0))] > th).astype(np.uint8)
            # Map runner strip order -> vanilla SNES-12
            out = np.zeros((n_frames, 12), dtype=np.uint8)
            for src_i, dst_i in pr["to_snes12"].items():
                out[:, int(dst_i)] |= raw_on[:, int(src_i)]
            return out

        return None


def load_vod_source(vod_id: str) -> VodSource:
    """Load a downloaded VOD by ID (or path to a custom vod_manifest.json)."""
    p = Path(vod_id)
    if p.name == vod_id and p.suffix != ".json":
        p = YT_REF_DIR / vod_id / "vod_manifest.json"
    if p.is_file() and p.suffix == ".json":
        cfg = json.loads(p.read_text())
        vid_path = (p.parent / cfg["video_rel"]).resolve()
        if not vid_path.is_file():
            raise FileNotFoundError(f"VOD video not found: {vid_path}")
        return VodSource(
            video_id=cfg.get("video_id", p.parent.name),
            label=cfg.get("label", p.stem),
            video_path=vid_path,
            fps=float(cfg.get("fps", 60.0)),
            game_box=tuple(int(x) for x in cfg["game_box"]),
            config=cfg,
        )

    if vod_id not in KNOWN_VOD_CONFIGS:
        raise KeyError(
            f"Unknown VOD {vod_id!r}. Known: {sorted(KNOWN_VOD_CONFIGS)} or pass path to manifest JSON."
        )
    cfg = KNOWN_VOD_CONFIGS[vod_id]
    root = YT_REF_DIR / vod_id
    vid_path = root / cfg["video_rel"]
    if not vid_path.is_file():
        raise FileNotFoundError(f"VOD video not found: {vid_path}")
    return VodSource(
        video_id=vod_id,
        label=cfg["label"],
        video_path=vid_path,
        fps=float(cfg["fps"]),
        game_box=tuple(int(x) for x in cfg["game_box"]),
        config=cfg,
    )


def auto_calibrate_game_box(
    video_path: Path,
    sample_ts_s: float,
    emu_hud_gray: np.ndarray,
    init_box: tuple[int, int, int, int],
) -> tuple[tuple[int, int, int, int], float]:
    """Coordinate-descent HUD matcher to calibrate exact 256x224 crop on any new VOD."""
    probe = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(video_path),
    ]).decode().strip()
    w, h = (int(v) for v in probe.split("x"))
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error", "-ss", f"{sample_ts_s:.3f}",
        "-i", str(video_path), "-frames:v", "1",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ])
    fr = np.frombuffer(raw, np.uint8).reshape(h, w, 3)

    box = list(init_box)
    best_corr = -1.0
    for step in (8, 4, 2, 1):
        improved = True
        while improved:
            improved = False
            for idx in range(4):
                for delta in (-step, step):
                    cand = list(box)
                    cand[idx] += delta
                    x, y, ww, hh = cand
                    if x < 0 or y < 0 or ww < 256 or hh < 224 or x + ww > w or y + hh > h:
                        continue
                    r = cv2.resize(fr[y : y + hh, x : x + ww], (SNES_W, SNES_H), interpolation=cv2.INTER_AREA)
                    vh = cv2.cvtColor(r[4:29, 8:190], cv2.COLOR_RGB2GRAY)
                    c = float(cv2.matchTemplate(vh, emu_hud_gray, cv2.TM_CCOEFF_NORMED)[0, 0])
                    if c > best_corr + 1e-4:
                        best_corr = c
                        box = cand
                        improved = True
    return (box[0], box[1], box[2], box[3]), round(best_corr, 4)


def _trim_active_gameplay(frames_rgb: np.ndarray) -> tuple[int, int]:
    """Find ``[start, end_exclusive)`` of active gameplay (non-black playfield + visible HUD)."""
    # HUD top bar brightness + playfield variance/brightness
    hud_luma = frames_rgb[:, 6:28, 12:180].mean(axis=(1, 2, 3))
    pf_luma = frames_rgb[:, HUD_H + 8 : SNES_H - 8, 8 : SNES_W - 8].mean(axis=(1, 2, 3))
    pf_std = frames_rgb[:, HUD_H + 8 : SNES_H - 8, 8 : SNES_W - 8].std(axis=(1, 2, 3))
    # Door fades darken the playfield (pf_luma drops near 0 while HUD may stay dimly lit)
    luma_thresh = max(8.0, float(np.percentile(pf_luma, 75)) * 0.25)
    active = (hud_luma > 10.0) & (pf_luma > luma_thresh) & (pf_std > 6.0)
    idx = np.nonzero(active)[0]
    if len(idx) < 4:
        return 0, len(frames_rgb)
    # Find longest contiguous active span (allowing up to 8-frame lightning/flash dips)
    best_s, best_e = int(idx[0]), int(idx[0]) + 1
    cur_s, cur_e = int(idx[0]), int(idx[0]) + 1
    for k in idx[1:]:
        ki = int(k)
        if ki <= cur_e + 10:
            cur_e = ki + 1
        else:
            if cur_e - cur_s > best_e - best_s:
                best_s, best_e = cur_s, cur_e
            cur_s, cur_e = ki, ki + 1
    if cur_e - cur_s > best_e - best_s:
        best_s, best_e = cur_s, cur_e
    # Trim 2 boundary fade frames when clip is long enough to avoid door-fade locator blips
    if best_e - best_s > 20:
        best_s += 2
        best_e -= 2
    return best_s, best_e


# ---------------------------------------------------------------------------
# 3. Emulator Room Reference & Samus-Free Background Mosaic
# ---------------------------------------------------------------------------

@dataclass
class OurRoomRef:
    row_num: int
    room_id: int
    room_name: str
    room_w: int
    room_h: int
    x: np.ndarray             # (N,) float32 world X (gs==8)
    y: np.ndarray             # (N,) float32 world Y (gs==8)
    scroll_x: np.ndarray      # (N,) float32 BG1 scroll X
    scroll_y: np.ndarray      # (N,) float32 BG1 scroll Y
    sx: np.ndarray            # (N,) float32 screen X
    sy: np.ndarray            # (N,) float32 screen Y
    pose_coarse: np.ndarray   # (N,) int32
    pose_fine: np.ndarray     # (N,) int32
    facing: np.ndarray        # (N,) int32
    buttons: np.ndarray       # (N, 12) uint8
    total_row_frames: int
    mosaic_rgb: np.ndarray    # (mh, mw, 3) uint8 Samus-free room playfield mosaic
    mosaic_mask: np.ndarray   # (mh, mw) bool valid pixels
    mosaic_x0: int            # room X corresponding to mosaic col 0
    mosaic_y0: int            # room Y corresponding to mosaic row 0


def build_our_room_reference(
    row_num: int,
    *,
    stem: Path = DEFAULT_PRKD_STEM,
    state_dir: Path = DEFAULT_STATE_DIR,
) -> OurRoomRef:
    """Replay our PRKD row from its saved entry state and stitch a Samus-free room mosaic."""
    from retro_harness.env import read_state_bytes
    from super_metroid.dev.common import make_dev_env

    rep = json.loads(stem.with_suffix(".json").read_text())
    actions = np.load(stem.with_suffix(".npz"))["actions"]
    rows = rep["rows"]
    start_f = sum(int(r["frames"]) for r in rows[:row_num])
    row_info = rows[row_num]
    n_frames = int(row_info["frames"])
    room_id = int(row_info["room"], 16)
    room_name = str(row_info["name"])

    room_idx = load_room_index()
    rp = room_idx.get(room_id)
    room_w = rp.width_px if rp else 2048
    room_h = rp.height_px if rp else 2048

    st_path = state_dir / f"v4_row_{row_num:03d}_entry.state"
    if not st_path.is_file():
        raise FileNotFoundError(f"Saved entry state missing for row {row_num}: {st_path}")

    env = make_dev_env()
    env.reset()
    env.em.set_state(read_state_bytes(st_path))

    xs, ys, scxs, scys, sxs, sys_, cp_list, fp_list, fac_list, btn_list = (
        [], [], [], [], [], [], [], [], [], [],
    )
    play_frames: list[tuple[int, int, int, int, np.ndarray]] = []

    try:
        for t in range(n_frames):
            act = actions[start_f + t]
            obs, *_ = env.step(act)
            m = env.data.memory.blocks[0x7E0000]
            u16 = lambda a: int(m[a]) | (int(m[a + 1]) << 8)
            gs = u16(0x0998)
            cur_room = u16(0x079B)
            if gs != 8 or cur_room != room_id:
                continue
            wx = u16(0x0AF6) + m[0x0AF9] / 256.0
            wy = u16(0x0AFA) + m[0x0AFD] / 256.0
            scx = u16(0x0911)
            scy = u16(0x0915)
            pose = u16(0x0A1C)
            facing = 1 if int(m[0x0A1E]) == 8 else 0
            mtype = int(m[0x0A1F])
            spd = u16(0x0B3E)
            spk = u16(0x0A68)
            xs.append(wx)
            ys.append(wy)
            scxs.append(scx)
            scys.append(scy)
            sxs.append(wx - scx)
            sys_.append(wy - scy)
            cp_list.append(map_coarse_pose(pose, mtype, spd, spk))
            fp_list.append(pose)
            fac_list.append(facing)
            btn_list.append(act.astype(np.uint8))
            # Subsample frames for fast mosaic stitching
            if len(play_frames) == 0 or (t % 3 == 0):
                play_frames.append((scx, scy, int(round(wx - scx)), int(round(wy - scy)), obs[HUD_H:SNES_H].copy()))
    finally:
        env.close()

    if not xs:
        raise RuntimeError(f"Row {row_num} ({room_name}) produced zero gs=8 frames")

    # Stitch Samus-free room background mosaic in exact room coordinates
    # Playfield row 0 corresponds to room_y = scy + HUD_H
    min_scx = min(p[0] for p in play_frames)
    max_scx = max(p[0] for p in play_frames)
    min_scy = min(p[1] for p in play_frames)
    max_scy = max(p[1] for p in play_frames)

    mx0 = min_scx
    my0 = min_scy + HUD_H
    mw = (max_scx - min_scx) + SNES_W
    mh = (max_scy - min_scy) + PLAY_H

    acc = np.zeros((mh, mw, 3), dtype=np.float32)
    cnt = np.zeros((mh, mw), dtype=np.float32)
    fallback_rgb = np.zeros((mh, mw, 3), dtype=np.uint8)
    fallback_mask = np.zeros((mh, mw), dtype=bool)

    for scx, scy, sx_i, sy_i, pf in play_frames:
        ox = scx - mx0
        oy = (scy + HUD_H) - my0
        if ox < 0 or oy < 0 or ox + SNES_W > mw or oy + PLAY_H > mh:
            continue
        # Mask out Samus sprite box (+/- 22x, +/- 26y)
        valid = np.ones((PLAY_H, SNES_W), dtype=bool)
        sy_pf = sy_i - HUD_H
        y1 = max(0, sy_pf - 26)
        y2 = min(PLAY_H, sy_pf + 26)
        x1 = max(0, sx_i - 22)
        x2 = min(SNES_W, sx_i + 22)
        valid[y1:y2, x1:x2] = False

        roi_acc = acc[oy : oy + PLAY_H, ox : ox + SNES_W]
        roi_cnt = cnt[oy : oy + PLAY_H, ox : ox + SNES_W]
        roi_acc[valid] += pf[valid].astype(np.float32)
        roi_cnt[valid] += 1.0

        # Keep fallback in case a pixel was only ever seen under Samus
        fb_roi = fallback_mask[oy : oy + PLAY_H, ox : ox + SNES_W]
        need = ~fb_roi
        if need.any():
            fallback_rgb[oy : oy + PLAY_H, ox : ox + SNES_W][need] = pf[need]
            fb_roi[need] = True

    mosaic_mask = cnt > 0
    mosaic_rgb = fallback_rgb.copy()
    mosaic_rgb[mosaic_mask] = np.clip(
        acc[mosaic_mask] / cnt[mosaic_mask, None], 0, 255
    ).astype(np.uint8)
    mosaic_mask |= fallback_mask

    return OurRoomRef(
        row_num=row_num,
        room_id=room_id,
        room_name=room_name,
        room_w=room_w,
        room_h=room_h,
        x=np.asarray(xs, dtype=np.float32),
        y=np.asarray(ys, dtype=np.float32),
        scroll_x=np.asarray(scxs, dtype=np.float32),
        scroll_y=np.asarray(scys, dtype=np.float32),
        sx=np.asarray(sxs, dtype=np.float32),
        sy=np.asarray(sys_, dtype=np.float32),
        pose_coarse=np.asarray(cp_list, dtype=np.int32),
        pose_fine=np.asarray(fp_list, dtype=np.int32),
        facing=np.asarray(fac_list, dtype=np.int32),
        buttons=np.stack(btn_list, axis=0),
        total_row_frames=n_frames,
        mosaic_rgb=mosaic_rgb,
        mosaic_mask=mosaic_mask,
        mosaic_x0=mx0,
        mosaic_y0=my0,
    )


# ---------------------------------------------------------------------------
# 4. Camera Scroll Tracker + World Path Estimator
# ---------------------------------------------------------------------------

def _estimate_frame_scroll_delta(
    prev_gray: np.ndarray,
    curr_gray: np.ndarray,
    prev_grad: np.ndarray,
    curr_grad: np.ndarray,
    sx_prev: float,
    sy_prev: float,
    sx_curr: float,
    sy_curr: float,
    hann: np.ndarray,
) -> tuple[int, int]:
    """Estimate integer SNES camera scroll ``(dx_cam, dy_cam)`` from ``t-1`` to ``t``.

    When the camera moves RIGHT by ``+dx_cam`` pixels, background tiles move LEFT
    on screen by ``-dx_cam`` pixels. Masks out Samus on both frames before
    gradient phase correlation + local integer SAD refinement.
    """
    g0 = prev_grad.copy()
    g1 = curr_grad.copy()
    for arr, sx, sy in ((g0, sx_prev, sy_prev), (g1, sx_curr, sy_curr)):
        x1 = max(0, int(sx) - 24)
        x2 = min(SNES_W, int(sx) + 24)
        y1 = max(0, int(sy - HUD_H) - 28)
        y2 = min(PLAY_H, int(sy - HUD_H) + 28)
        arr[y1:y2, x1:x2] = 0.0

    # Phase correlation returns shift (shift_x, shift_y) of g1 relative to g0:
    # if camera moved +dx_cam, g1 shifted by -dx_cam -> dx_cam = -shift_x
    (shift_x, shift_y), resp = cv2.phaseCorrelate(g0, g1, hann)
    if resp < 0.05 or abs(shift_x) > 16.5 or abs(shift_y) > 16.5:
        cand_dx, cand_dy = 0, 0
    else:
        cand_dx = int(round(-shift_x))
        cand_dy = int(round(-shift_y))

    # Refine over integer +/- 2px neighborhood + always test (0, 0) using masked SAD
    # Mask Samus region in curr_gray
    mask = np.ones((PLAY_H, SNES_W), dtype=bool)
    x1 = max(0, int(sx_curr) - 22)
    x2 = min(SNES_W, int(sx_curr) + 22)
    y1 = max(0, int(sy_curr - HUD_H) - 26)
    y2 = min(PLAY_H, int(sy_curr - HUD_H) + 26)
    mask[y1:y2, x1:x2] = False

    def _sad(dx_c: int, dy_c: int) -> float:
        # Background pixel at (x, y) in curr came from (x + dx_c, y + dy_c) in prev
        px0 = max(0, dx_c)
        px1 = min(SNES_W, SNES_W + dx_c)
        cx0 = max(0, -dx_c)
        cx1 = min(SNES_W, SNES_W - dx_c)
        py0 = max(0, dy_c)
        py1 = min(PLAY_H, PLAY_H + dy_c)
        cy0 = max(0, -dy_c)
        cy1 = min(PLAY_H, PLAY_H - dy_c)
        if cx1 - cx0 < 120 or cy1 - cy0 < 100:
            return 1e9
        m_sub = mask[cy0:cy1, cx0:cx1]
        diff = np.abs(
            curr_gray[cy0:cy1, cx0:cx1].astype(np.int16)
            - prev_gray[py0:py1, px0:px1].astype(np.int16)
        )
        return float(diff[m_sub].mean())

    sad0 = _sad(0, 0)
    best_dx, best_dy, best_sad = 0, 0, sad0
    tested = {(0, 0)}
    for ddx in range(-2, 3):
        for ddy in range(-2, 3):
            cx = int(np.clip(cand_dx + ddx, -16, 16))
            cy = int(np.clip(cand_dy + ddy, -16, 16))
            if (cx, cy) in tested:
                continue
            tested.add((cx, cy))
            s = _sad(cx, cy)
            if s < best_sad:
                best_sad = s
                best_dx, best_dy = cx, cy

    # Require modest improvement over static camera to prevent false drift on noisy scenes
    if (best_dx != 0 or best_dy != 0) and (sad0 - best_sad) < 0.35:
        return 0, 0
    return best_dx, best_dy


def _match_frame_to_mosaic(
    frame_gray: np.ndarray,
    mosaic_gray: np.ndarray,
    mosaic_mask: np.ndarray,
    mosaic_x0: int,
    mosaic_y0: int,
    est_scx: float,
    est_scy: float,
    search_rad: int = 24,
) -> tuple[float, float, float] | None:
    """Match a 256x192 VOD playfield locally inside our room mosaic around ``(est_scx, est_scy)``."""
    mh, mw = mosaic_gray.shape
    # Center crop (192x128) avoids black HUD/edge borders and speeds up matchTemplate
    margin_x, margin_y = 32, 32
    tpl = frame_gray[margin_y : PLAY_H - margin_y, margin_x : SNES_W - margin_x]
    th, tw = tpl.shape

    exp_mx = int(round(est_scx)) - mosaic_x0 + margin_x
    exp_my = int(round(est_scy + HUD_H)) - mosaic_y0 + margin_y

    x0 = max(0, exp_mx - search_rad)
    y0 = max(0, exp_my - search_rad)
    x1 = min(mw, exp_mx + tw + search_rad)
    y1 = min(mh, exp_my + th + search_rad)
    if x1 - x0 < tw + 2 or y1 - y0 < th + 2:
        return None
    if mosaic_mask[y0:y1, x0:x1].mean() < 0.75:
        return None

    patch = mosaic_gray[y0:y1, x0:x1]
    res = cv2.matchTemplate(patch, tpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    if max_val < 0.50:
        return None
    found_mx = x0 + max_loc[0]
    found_my = y0 + max_loc[1]
    scx = float(found_mx - margin_x + mosaic_x0)
    scy = float(found_my - margin_y + mosaic_y0 - HUD_H)
    return scx, scy, float(max_val)


def track_camera_scroll(
    frames_rgb: np.ndarray,
    preds: ClipPredictions,
    ref: OurRoomRef,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Track drift-corrected room camera ``(scroll_x, scroll_y)`` across a VOD clip."""
    t_len = len(frames_rgb)
    grays = [cv2.cvtColor(frames_rgb[i, HUD_H:SNES_H], cv2.COLOR_RGB2GRAY) for i in range(t_len)]
    grads = [
        cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3) + cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
        for g in grays
    ]
    hann = cv2.createHanningWindow((SNES_W, PLAY_H), cv2.CV_32F)

    # 1. Raw frame-to-frame camera deltas
    dxs = np.zeros(t_len, dtype=np.float32)
    dys = np.zeros(t_len, dtype=np.float32)
    for i in range(1, t_len):
        dx_c, dy_c = _estimate_frame_scroll_delta(
            grays[i - 1], grays[i], grads[i - 1], grads[i],
            float(preds.sx[i - 1]), float(preds.sy[i - 1]),
            float(preds.sx[i]), float(preds.sy[i]),
            hann,
        )
        dxs[i] = dx_c
        dys[i] = dy_c

    # 2. Integrate from known room entry scroll
    scx_raw = float(ref.scroll_x[0]) + np.cumsum(dxs)
    scy_raw = float(ref.scroll_y[0]) + np.cumsum(dys)

    # 3. Collect high-confidence room-mosaic anchors (plus exact entry & exit anchors)
    mosaic_gray = cv2.cvtColor(ref.mosaic_rgb, cv2.COLOR_RGB2GRAY)
    anchors: list[tuple[int, float, float, float]] = []

    # Entry anchor (always anchored to known door scroll; refined on mosaic if possible)
    m_ent = _match_frame_to_mosaic(
        grays[0], mosaic_gray, ref.mosaic_mask, ref.mosaic_x0, ref.mosaic_y0,
        float(ref.scroll_x[0]), float(ref.scroll_y[0]), search_rad=16,
    )
    if m_ent is not None:
        anchors.append((0, m_ent[0], m_ent[1], m_ent[2]))
    else:
        anchors.append((0, float(ref.scroll_x[0]), float(ref.scroll_y[0]), 0.90))

    # Periodic mosaic anchors every 12 frames (tracks camera accurately whenever Zeni overlaps our tiles)
    last_err_x, last_err_y = 0.0, 0.0
    mosaic_hits = 0
    for i in range(12, t_len - 8, 12):
        est_x = float(scx_raw[i]) + last_err_x
        est_y = float(scy_raw[i]) + last_err_y
        m_hit = _match_frame_to_mosaic(
            grays[i], mosaic_gray, ref.mosaic_mask, ref.mosaic_x0, ref.mosaic_y0,
            est_x, est_y, search_rad=28,
        )
        if m_hit is not None and m_hit[2] >= 0.54:
            # Reject wild jumps (>60px) relative to running estimate
            if abs(m_hit[0] - est_x) <= 48 and abs(m_hit[1] - est_y) <= 48:
                anchors.append((i, m_hit[0], m_hit[1], m_hit[2]))
                last_err_x = m_hit[0] - float(scx_raw[i])
                last_err_y = m_hit[1] - float(scy_raw[i])
                mosaic_hits += 1

    # Exit anchor (Zeni leaves through the exact same exit door in PRKD!)
    m_ex = _match_frame_to_mosaic(
        grays[-1], mosaic_gray, ref.mosaic_mask, ref.mosaic_x0, ref.mosaic_y0,
        float(ref.scroll_x[-1]), float(ref.scroll_y[-1]), search_rad=24,
    )
    if m_ex is not None:
        anchors.append((t_len - 1, m_ex[0], m_ex[1], m_ex[2]))
    else:
        anchors.append((t_len - 1, float(ref.scroll_x[-1]), float(ref.scroll_y[-1]), 0.85))

    # 4. Piecewise-linear drift interpolation across anchors
    a_frames = np.array([a[0] for a in anchors], dtype=np.float32)
    a_err_x = np.array([a[1] - scx_raw[a[0]] for a in anchors], dtype=np.float32)
    a_err_y = np.array([a[2] - scy_raw[a[0]] for a in anchors], dtype=np.float32)
    t_grid = np.arange(t_len, dtype=np.float32)

    corr_x = np.interp(t_grid, a_frames, a_err_x)
    corr_y = np.interp(t_grid, a_frames, a_err_y)
    scx = np.clip(scx_raw + corr_x, 0.0, max(0.0, float(ref.room_w - SNES_W)))
    scy = np.clip(scy_raw + corr_y, 0.0, max(0.0, float(ref.room_h - SNES_H)))

    raw_exit_drift = float(
        np.hypot(
            (scx_raw[-1] - ref.scroll_x[-1]),
            (scy_raw[-1] - ref.scroll_y[-1]),
        )
    )
    diag = {
        "n_anchors": len(anchors),
        "mosaic_hits": mosaic_hits,
        "raw_exit_drift_px": round(raw_exit_drift, 2),
        "entry_match_corr": round(anchors[0][3], 3),
        "exit_match_corr": round(anchors[-1][3], 3),
    }
    return scx.astype(np.float32), scy.astype(np.float32), diag


# ---------------------------------------------------------------------------
# 5. Path Distance, Comparison Metrics, Beam Guide Export & Visual Plot
# ---------------------------------------------------------------------------

def _path_distance(x: np.ndarray, y: np.ndarray) -> float:
    if len(x) < 2:
        return 0.0
    return float(np.hypot(np.diff(x), np.diff(y)).sum())


def _spatial_divergence(
    ox: np.ndarray, oy: np.ndarray, zx: np.ndarray, zy: np.ndarray
) -> dict[str, Any]:
    """Symmetric nearest-point spatial divergence between our path and Zeni's path."""
    p_ours = np.stack([ox, oy], axis=1)  # (N, 2)
    p_zeni = np.stack([zx, zy], axis=1)  # (M, 2)
    # Subsample slightly if huge to keep pairwise distance matrix tiny & fast
    so = p_ours[:: max(1, len(p_ours) // 600)]
    sz = p_zeni[:: max(1, len(p_zeni) // 600)]
    dmat = np.hypot(
        so[:, None, 0] - sz[None, :, 0],
        so[:, None, 1] - sz[None, :, 1],
    )
    d_o2z = dmat.min(axis=1)
    d_z2o = dmat.min(axis=0)
    sym_mean = float(0.5 * (d_o2z.mean() + d_z2o.mean()))
    sym_p90 = float(max(np.percentile(d_o2z, 90), np.percentile(d_z2o, 90)))
    hausdorff = float(max(d_o2z.max(), d_z2o.max()))

    # Top 3 well-separated spatial hotspots where Zeni goes somewhere we did not
    hotspots: list[dict[str, float]] = []
    order = np.argsort(-d_z2o)
    for idx in order:
        if d_z2o[idx] < 24.0:
            break
        pt = sz[idx]
        if any(np.hypot(pt[0] - h["zeni_x"], pt[1] - h["zeni_y"]) < 64.0 for h in hotspots):
            continue
        hotspots.append({
            "zeni_x": round(float(pt[0]), 1),
            "zeni_y": round(float(pt[1]), 1),
            "dist_to_ours_px": round(float(d_z2o[idx]), 1),
        })
        if len(hotspots) >= 3:
            break

    return {
        "mean_px": round(sym_mean, 1),
        "p90_px": round(sym_p90, 1),
        "hausdorff_px": round(hausdorff, 1),
        "hotspots": hotspots,
    }


def _export_beam_guide(x: np.ndarray, y: np.ndarray, step_px: float = 24.0) -> list[list[int]]:
    """Resample traced (x, y) trajectory into clean waypoints for ``routes/skills/beam.py``."""
    if len(x) == 0:
        return []
    pts: list[list[int]] = [[int(round(float(x[0]))), int(round(float(y[0])))]]
    for i in range(1, len(x) - 1):
        px, py = float(x[i]), float(y[i])
        if np.hypot(px - pts[-1][0], py - pts[-1][1]) >= step_px:
            pts.append([int(round(px)), int(round(py))])
    last = [int(round(float(x[-1]))), int(round(float(y[-1])))]
    if last != pts[-1]:
        pts.append(last)
    return pts


def _pose_breakdown(pose_coarse: np.ndarray) -> dict[str, float]:
    n = max(1, len(pose_coarse))
    return {
        POSE_CLASSES[i]: round(float((pose_coarse == i).sum()) / n, 4)
        for i in range(len(POSE_CLASSES))
    }


def _button_stats(buttons: np.ndarray) -> dict[str, dict[str, float | int]]:
    n = max(1, len(buttons))
    out: dict[str, dict[str, float | int]] = {}
    for bi, name in enumerate(SNES12_NAMES):
        col = buttons[:, bi] >= 0.5
        presses = int(np.count_nonzero(col[1:] & ~col[:-1])) if len(col) > 1 else int(col.any())
        out[name] = {
            "duty": round(float(col.mean()), 4),
            "presses": presses,
            "frames": int(col.sum()),
        }
    return out


def _diagnose_differences(
    ours_f: int,
    zeni_f: int,
    ours_dist: float,
    zeni_dist: float,
    spatial: dict[str, Any],
    ours_pose: dict[str, float],
    zeni_pose: dict[str, float],
) -> list[str]:
    """Generate concise, actionable reasons why our bot trails Zeni in this room."""
    tags: list[str] = []
    if ours_pose.get("knockback", 0.0) - zeni_pose.get("knockback", 0.0) > 0.015:
        tags.append("our_knockback_hits")
    if ours_pose.get("stand", 0.0) - zeni_pose.get("stand", 0.0) > 0.06:
        tags.append("excess_standing_idle")
    if zeni_pose.get("speed_spark", 0.0) - ours_pose.get("speed_spark", 0.0) > 0.04:
        tags.append("zeni_uses_speed_or_shinespark")
    if zeni_pose.get("morph_ball", 0.0) - ours_pose.get("morph_ball", 0.0) > 0.08:
        tags.append("zeni_more_morph_or_mockball")
    if zeni_pose.get("wall_jump", 0.0) - ours_pose.get("wall_jump", 0.0) > 0.025:
        tags.append("zeni_more_wall_jumps")
    if spatial["p90_px"] > 48.0 or spatial["mean_px"] > 28.0:
        tags.append("different_route_geometry")
    if ours_dist > zeni_dist * 1.15 and (ours_dist - zeni_dist) > 80.0:
        tags.append("extra_path_distance_or_backtrack")
    ours_spd = ours_dist / max(1, ours_f)
    zeni_spd = zeni_dist / max(1, zeni_f)
    if zeni_spd > ours_spd * 1.15:
        tags.append("higher_zeni_avg_speed")
    if not tags:
        tags.append("execution_pace_or_timing")
    return tags


def _render_comparison_plot(
    out_png: Path,
    ref: OurRoomRef,
    zx: np.ndarray,
    zy: np.ndarray,
    z_pose: np.ndarray,
    z_btns: np.ndarray,
    comp: dict[str, Any],
) -> None:
    """Render an overlaid Our-vs-Zeni trajectory map + pose/button strip PNG."""
    # Canvas based on room mosaic (scaled nicely if very wide/tall)
    mh, mw, _ = ref.mosaic_rgb.shape
    scale = min(1.0, 1280.0 / max(1, mw), 640.0 / max(1, mh))
    scale = max(scale, 0.35)
    cw, ch = max(320, int(round(mw * scale))), max(220, int(round(mh * scale)))
    bg = cv2.resize(ref.mosaic_rgb, (cw, ch), interpolation=cv2.INTER_AREA)
    # Darken background slightly so paths pop out clearly
    bg = (bg.astype(np.float32) * 0.62).astype(np.uint8)

    def _to_canvas(rx: np.ndarray, ry: np.ndarray) -> np.ndarray:
        px = np.clip((rx - ref.mosaic_x0) * scale, 0, cw - 1)
        py = np.clip((ry - ref.mosaic_y0) * scale, 0, ch - 1)
        return np.stack([px, py], axis=1).astype(np.int32)

    pts_ours = _to_canvas(ref.x, ref.y)
    pts_zeni = _to_canvas(zx, zy)

    # BGR for cv2 drawing: Ours = Red/Orange (40, 80, 255), Zeni = Cyan/Lime (255, 230, 40)
    canvas_bgr = cv2.cvtColor(bg, cv2.COLOR_RGB2BGR)
    if len(pts_ours) > 1:
        cv2.polylines(canvas_bgr, [pts_ours], False, (50, 90, 255), 2, cv2.LINE_AA)
    if len(pts_zeni) > 1:
        cv2.polylines(canvas_bgr, [pts_zeni], False, (240, 235, 50), 2, cv2.LINE_AA)

    # Mark entry (green circle) and exit (magenta square)
    cv2.circle(canvas_bgr, tuple(pts_ours[0]), 6, (60, 240, 60), -1)
    cv2.rectangle(
        canvas_bgr,
        (int(pts_ours[-1][0]) - 5, int(pts_ours[-1][1]) - 5),
        (int(pts_ours[-1][0]) + 5, int(pts_ours[-1][1]) + 5),
        (230, 80, 240), -1,
    )

    # Mark top spatial divergence hotspots
    for hi, hs in enumerate(comp["spatial_divergence"]["hotspots"], 1):
        hx = int(np.clip((hs["zeni_x"] - ref.mosaic_x0) * scale, 8, cw - 8))
        hy = int(np.clip((hs["zeni_y"] - ref.mosaic_y0) * scale, 8, ch - 8))
        cv2.circle(canvas_bgr, (hx, hy), 9, (0, 220, 255), 2)
        cv2.putText(canvas_bgr, f"D{hi}", (hx + 10, hy + 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 220, 255), 1, cv2.LINE_AA)

    # Header + Pose/Button timeline strip below map
    panel_w = max(cw, 900)
    header_h = 56
    strip_h = 112
    full = np.full((header_h + ch + strip_h, panel_w, 3), 20, dtype=np.uint8)
    x_off = (panel_w - cw) // 2
    full[header_h : header_h + ch, x_off : x_off + cw] = canvas_bgr

    title = (
        f"R{ref.row_num:03d} {ref.room_name} (0x{ref.room_id:04X}) [{comp['vod_id']}]  "
        f"Ours={comp['ours_play_f']}f ({comp['ours_dist_px']:.0f}px) vs "
        f"Zeni={comp['zeni_play_f']}f ({comp['zeni_dist_px']:.0f}px)  "
        f"Diff={comp['diff_play_f']:+d}f  Div={comp['spatial_divergence']['mean_px']:.0f}px"
    )
    cv2.putText(full, title[:130], (10, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (235, 235, 235), 1, cv2.LINE_AA)
    sub = (
        f"Red=Ours  Cyan=Zeni  BtnLag={comp.get('button_offset_used', 0):+d}f  "
        f"Tags: {', '.join(comp['diagnosis'])}"
    )
    cv2.putText(full, sub[:136], (10, 44), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (175, 210, 255), 1, cv2.LINE_AA)

    # Pose color palette (BGR)
    pose_colors = [
        (130, 130, 130), # 0 stand
        (80, 210, 80),   # 1 run
        (240, 180, 50),  # 2 jump
        (255, 120, 40),  # 3 spin_jump
        (255, 60, 220),  # 4 wall_jump
        (180, 140, 80),  # 5 fall
        (80, 160, 180),  # 6 crouch
        (60, 220, 240),  # 7 morph_ball
        (255, 255, 80),  # 8 speed_spark
        (160, 100, 160), # 9 turn
        (40, 40, 245),   # 10 knockback
        (90, 90, 90),    # 11 other
    ]
    bar_x0, bar_w = 88, panel_w - 104
    y_base = header_h + ch + 10
    max_f = max(len(ref.pose_coarse), len(z_pose), 1)

    for label_txt, p_arr, y0 in (
        ("Ours Pose", ref.pose_coarse, y_base),
        ("Zeni Pose", z_pose, y_base + 24),
    ):
        cv2.putText(full, label_txt, (8, y0 + 13), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (210, 210, 210), 1, cv2.LINE_AA)
        for px_i in range(bar_w):
            fi = int(px_i * max_f / bar_w)
            if fi < len(p_arr):
                c = pose_colors[int(p_arr[fi]) % len(pose_colors)]
                full[y0 : y0 + 16, bar_x0 + px_i] = c

    # Key Zeni button activity rows (A=Jump, B=Dash, X=Shoot, Down)
    y_btn = y_base + 52
    cv2.putText(full, "Zeni Btns", (8, y_btn + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (210, 210, 210), 1, cv2.LINE_AA)
    btn_rows = [(8, (255, 220, 60)), (0, (80, 230, 90)), (9, (80, 100, 255)), (5, (230, 120, 230))]
    for ri, (bidx, col) in enumerate(btn_rows):
        ry0 = y_btn + ri * 9
        for px_i in range(bar_w):
            fi = int(px_i * max_f / bar_w)
            if fi < len(z_btns) and z_btns[fi, bidx] >= 0.5:
                full[ry0 : ry0 + 7, bar_x0 + px_i] = col

    out_png.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_png), full)


def trace_vod_room(
    vod: VodSource,
    row_num: int,
    clf: VodFrameClassifier,
    *,
    our_stem: Path = DEFAULT_PRKD_STEM,
    state_dir: Path = DEFAULT_STATE_DIR,
    button_offset: int = 0,
    out_dir: Path | None = None,
    save_plot: bool = True,
) -> dict[str, Any]:
    """Trace one PRKD room in a VOD and compare path, distance, pose & buttons vs our bot."""
    ent_f, ex_f = vod.room_window_frames(row_num)
    ref = build_our_room_reference(row_num, stem=our_stem, state_dir=state_dir)

    # Decode with small padding so active-gameplay trimmer catches exact room boundaries
    default_pad = 90 if vod.config.get("splits_mode") == "prkd_route_json" else 20
    pad = int(vod.config.get("clip_padding_frames", default_pad))
    frames_raw, f0_abs = vod.extract_game_clip(ent_f, ex_f, pad_before=pad, pad_after=pad)
    a0, a1 = _trim_active_gameplay(frames_raw)
    frames = frames_raw[a0:a1]
    clip_start_abs = f0_abs + a0
    t_len = len(frames)

    # Run Stage A (locator) + Stage B (pose / buttons / velocity) on GPU
    preds = clf.predict_clip(frames)

    # Track drift-corrected room camera scroll
    scx, scy, cam_diag = track_camera_scroll(frames, preds, ref)

    # World path (x, y) in room pixels
    zx = np.clip(scx + preds.sx, 0.0, float(ref.room_w - 1)).astype(np.float32)
    zy = np.clip(scy + preds.sy, 0.0, float(ref.room_h - 1)).astype(np.float32)

    # Despike isolated 1-frame outliers (>22px jump from local 3-frame median)
    if t_len >= 5:
        zx_med = cv2.medianBlur(zx.reshape(1, -1), 3).reshape(-1)
        zy_med = cv2.medianBlur(zy.reshape(1, -1), 3).reshape(-1)
        bad = np.hypot(zx - zx_med, zy - zy_med) > 22.0
        zx[bad] = zx_med[bad]
        zy[bad] = zy_med[bad]

    # Overlay buttons (if available), shifted by calibrated lag + per-room agreement check
    ov_raw = vod.extract_overlay_buttons(clip_start_abs, t_len)
    ov_aligned = shift_buttons(ov_raw, button_offset) if ov_raw is not None else None
    btn_used = ov_aligned if ov_aligned is not None else (preds.button_probs >= 0.5).astype(np.uint8)
    overlay_check = (
        estimate_button_offset(preds.button_probs, ov_raw, max_lag=12)
        if ov_raw is not None and t_len >= 50
        else None
    )

    ours_dist = _path_distance(ref.x, ref.y)
    zeni_dist = _path_distance(zx, zy)
    spatial = _spatial_divergence(ref.x, ref.y, zx, zy)
    ours_pose = _pose_breakdown(ref.pose_coarse)
    zeni_pose = _pose_breakdown(preds.pose_coarse)
    ours_btns = _button_stats(ref.buttons)
    zeni_btns_overlay = _button_stats(ov_aligned) if ov_aligned is not None else None
    zeni_btns_pred = _button_stats(preds.button_probs)
    diagnosis = _diagnose_differences(
        len(ref.x), t_len, ours_dist, zeni_dist, spatial, ours_pose, zeni_pose
    )
    beam_guide = _export_beam_guide(zx, zy, step_px=24.0)

    result: dict[str, Any] = {
        "vod_id": vod.video_id,
        "row": row_num,
        "room_id": f"0x{ref.room_id:04X}",
        "room_name": ref.room_name,
        "room_size_px": [ref.room_w, ref.room_h],
        "vod_clip_start_frame": int(clip_start_abs),
        "vod_clip_end_frame": int(clip_start_abs + t_len),
        "ours_play_f": int(len(ref.x)),
        "ours_row_f": int(ref.total_row_frames),
        "zeni_play_f": int(t_len),
        "diff_play_f": int(len(ref.x) - t_len),
        "pct_diff_play": round(100.0 * (len(ref.x) - t_len) / max(1, t_len), 2),
        "ours_dist_px": round(ours_dist, 1),
        "zeni_dist_px": round(zeni_dist, 1),
        "extra_dist_px": round(ours_dist - zeni_dist, 1),
        "ours_avg_speed_pxf": round(ours_dist / max(1, len(ref.x)), 3),
        "zeni_avg_speed_pxf": round(zeni_dist / max(1, t_len), 3),
        "spatial_divergence": spatial,
        "camera_tracking": cam_diag,
        "ours_pose_breakdown": ours_pose,
        "zeni_pose_breakdown": zeni_pose,
        "ours_buttons": ours_btns,
        "zeni_buttons_pred": zeni_btns_pred,
        "zeni_buttons_overlay": zeni_btns_overlay,
        "button_offset_used": int(button_offset),
        "room_offset_check": (
            {
                "best_lag": overlay_check["best_lag"],
                "best_score": overlay_check["best_score"],
                "lag_zero_score": overlay_check["lag_zero_score"],
            }
            if overlay_check
            else None
        ),
        "diagnosis": diagnosis,
        "beam_guide_xy": beam_guide,
    }

    if out_dir is not None:
        rdir = out_dir / vod.video_id / f"r{row_num:03d}_{ref.room_id:04X}"
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "comparison.json").write_text(json.dumps(result, indent=2) + "\n")
        np.savez_compressed(
            rdir / "trace.npz",
            zeni_x=zx,
            zeni_y=zy,
            zeni_scroll_x=scx,
            zeni_scroll_y=scy,
            zeni_sx=preds.sx,
            zeni_sy=preds.sy,
            zeni_pose_coarse=preds.pose_coarse,
            zeni_pose_fine=preds.pose_fine,
            zeni_facing=preds.facing,
            zeni_button_probs=preds.button_probs,
            zeni_vel_xy=preds.vel_xy,
            zeni_buttons_overlay=ov_aligned if ov_aligned is not None else np.zeros((0, 12), dtype=np.uint8),
            ours_x=ref.x,
            ours_y=ref.y,
            ours_scroll_x=ref.scroll_x,
            ours_scroll_y=ref.scroll_y,
            ours_pose_coarse=ref.pose_coarse,
            ours_buttons=ref.buttons,
        )
        if save_plot:
            plot_path = out_dir / "plots" / f"{vod.video_id}_r{row_num:03d}_{ref.room_id:04X}.png"
            _render_comparison_plot(plot_path, ref, zx, zy, preds.pose_coarse, btn_used, result)
            result["plot_path"] = str(plot_path)

    return result


def calibrate_vod_button_offset(
    vod: VodSource,
    clf: VodFrameClassifier,
    *,
    sample_rows: tuple[int, ...] = (13, 35, 41, 51, 70, 100, 126, 154),
    max_lag: int = 15,
) -> dict[str, Any]:
    """Estimate global input-display lag across several action-heavy rooms in a VOD."""
    all_probs: list[np.ndarray] = []
    all_ov: list[np.ndarray] = []
    per_row: list[dict[str, Any]] = []

    for rn in sample_rows:
        if rn not in vod.aligned_splits():
            continue
        ent_f, ex_f = vod.room_window_frames(rn)
        default_pad = 90 if vod.config.get("splits_mode") == "prkd_route_json" else 15
        pad = int(vod.config.get("clip_padding_frames", default_pad))
        frames_raw, f0_abs = vod.extract_game_clip(ent_f, ex_f, pad_before=pad, pad_after=pad)
        a0, a1 = _trim_active_gameplay(frames_raw)
        frames = frames_raw[a0:a1]
        if len(frames) < 80:
            continue
        ov = vod.extract_overlay_buttons(f0_abs + a0, len(frames))
        if ov is None or len(ov) != len(frames):
            continue
        preds = clf.predict_clip(frames)
        r_res = estimate_button_offset(preds.button_probs, ov, max_lag=max_lag)
        per_row.append({"row": rn, "frames": len(frames), "best_lag": r_res["best_lag"], "best_score": r_res["best_score"]})
        all_probs.append(preds.button_probs)
        all_ov.append(ov)

    if not all_probs:
        return {"vod_id": vod.video_id, "best_lag": 0, "error": "no overlay buttons decoded"}

    cat_p = np.concatenate(all_probs, axis=0)
    cat_o = np.concatenate(all_ov, axis=0)
    glob = estimate_button_offset(cat_p, cat_o, max_lag=max_lag)
    glob["vod_id"] = vod.video_id
    glob["total_frames"] = int(len(cat_p))
    glob["per_row"] = per_row
    return glob


def _chords_from_vod_comparison(comp: dict[str, Any]) -> tuple[str, ...]:
    """Build a compact beam-search chord set tailored to Zeni's observed pose/button profile."""
    from super_metroid.routes.skills.beam import with_pumps

    base: list[str] = [
        "-", "L", "R", "L+B", "R+B",
        "A", "L+A", "R+A", "L+B+A", "R+B+A",
        "X", "L+B+X", "R+B+X", "L+A+X", "R+A+X",
        "D", "U", "D+A", "SE", "Y",
    ]
    diag = set(comp.get("diagnosis", []))
    z_pose = comp.get("zeni_pose_breakdown", {})
    if "zeni_uses_speed_or_shinespark" in diag or z_pose.get("speed_spark", 0.0) > 0.03:
        for c in ("B", "D+B", "U+A", "r+A", "l+A", "L+B+A+X", "R+B+A+X"):
            if c not in base:
                base.append(c)
    if "zeni_more_morph_or_mockball" in diag or z_pose.get("morph_ball", 0.0) > 0.06:
        for c in ("D+L", "D+R", "D+X", "L+D+B", "R+D+B"):
            if c not in base:
                base.append(c)
    return with_pumps(base)


def _anchor_guide(
    guide_xy: list[list[int]] | list[tuple[int, int]],
    entry_xy: tuple[int, int],
    exit_xy: tuple[int, int],
    min_step: float = 28.0,
) -> tuple[tuple[int, int], ...]:
    """Ensure a guide polyline starts at exact entry_xy and ends at exit_xy."""
    pts: list[tuple[int, int]] = [(int(entry_xy[0]), int(entry_xy[1]))]
    for pt in guide_xy:
        px, py = int(pt[0]), int(pt[1])
        if np.hypot(px - pts[-1][0], py - pts[-1][1]) >= min_step:
            pts.append((px, py))
    ex = (int(exit_xy[0]), int(exit_xy[1]))
    if np.hypot(ex[0] - pts[-1][0], ex[1] - pts[-1][1]) >= 8.0:
        pts.append(ex)
    else:
        pts[-1] = ex
    return tuple(pts)


def _eval_beam_arm(
    env: Any,
    entry_bytes: bytes,
    spec: Any,
    dest_room: int,
    incumbent_leave: dict[str, int],
    *,
    offset: int = 0,
    keep: int = 8,
    settle_frames: int = 280,
) -> dict[str, Any]:
    """Run beam_search on one arm, settle in dest_room, and verify resource contract."""
    from retro_harness.actions import idle_action
    from super_metroid.routes.controller_common import wait_ordinary_room
    from super_metroid.routes.skills.beam import beam_search, smooth_actions, start_footing, _features
    from super_metroid.routes.skills.race import RolloutSession

    env.em.set_state(entry_bytes)
    env.data.update_ram()
    prep = RolloutSession(env)
    for _ in range(offset):
        prep.step(idle_action(), "ab:offset")
    start = env.em.get_state()
    footing = start_footing(_features(env))

    t0 = time.time()
    hits = beam_search(start, spec, keep=keep, footing=footing)
    search_s = round(time.time() - t0, 2)

    best_valid: dict[str, Any] | None = None
    best_any: dict[str, Any] | None = None

    for hit in hits:
        acts = hit.actions
        env.em.set_state(start)
        env.data.update_ram()
        trial = RolloutSession(env)
        for act in acts:
            trial.step(act, "ab:replay")
        try:
            st = wait_ordinary_room(trial, dest_room, settle_frames=settle_frames, label="ab")
        except (RuntimeError, TimeoutError):
            continue
        res = {
            "hp": int(st.health),
            "missiles": int(st.missiles),
            "supers": int(st.super_missiles),
            "power_bombs": int(st.power_bombs),
        }
        contract_ok = (
            res["hp"] >= incumbent_leave["hp"]
            and res["missiles"] >= incumbent_leave["missiles"]
            and res["supers"] >= incumbent_leave["supers"]
            and res["power_bombs"] >= incumbent_leave["power_bombs"]
        )
        cand = {
            "settled_frames": int(trial.frame),
            "door_frames": int(len(acts)),
            "resources": res,
            "contract_ok": contract_ok,
            "search_s": search_s,
            "hits_found": len(hits),
            "actions": np.asarray(acts, dtype=np.int8),
        }
        if best_any is None or cand["settled_frames"] < best_any["settled_frames"]:
            best_any = cand
        if contract_ok and (best_valid is None or cand["settled_frames"] < best_valid["settled_frames"]):
            best_valid = cand

    chosen = best_valid or best_any
    if chosen is None:
        return {"found": False, "contract_ok": False, "search_s": search_s, "hits_found": len(hits)}
    # Smooth only the single chosen winner if requested
    if spec.smooth and chosen.get("contract_ok"):
        sm_acts = smooth_actions(env, start, spec, chosen["actions"], footing=footing)
        env.em.set_state(start)
        env.data.update_ram()
        trial = RolloutSession(env)
        for act in sm_acts:
            trial.step(act, "ab:smooth")
        try:
            st = wait_ordinary_room(trial, dest_room, settle_frames=settle_frames, label="ab")
            res = {
                "hp": int(st.health),
                "missiles": int(st.missiles),
                "supers": int(st.super_missiles),
                "power_bombs": int(st.power_bombs),
            }
            ok_sm = (
                res["hp"] >= incumbent_leave["hp"]
                and res["missiles"] >= incumbent_leave["missiles"]
                and res["supers"] >= incumbent_leave["supers"]
                and res["power_bombs"] >= incumbent_leave["power_bombs"]
            )
            if ok_sm and int(trial.frame) <= chosen["settled_frames"]:
                chosen["settled_frames"] = int(trial.frame)
                chosen["door_frames"] = int(len(sm_acts))
                chosen["resources"] = res
                chosen["actions"] = np.asarray(sm_acts, dtype=np.int8)
        except (RuntimeError, TimeoutError):
            pass
    return {"found": True, **chosen}


def ab_test_vod_guide(
    row_num: int,
    *,
    vod_id: str = "dbDYK6db_uo",
    stem: Path = DEFAULT_PRKD_STEM,
    state_dir: Path = DEFAULT_STATE_DIR,
    out_dir: Path = DEFAULT_OUT_DIR,
    width: int = 96,
    chunk: int = 6,
    jobs: int = 8,
    test_offsets: tuple[int, ...] = (0, 3, 7, 13),
) -> dict[str, Any]:
    """Head-to-head ROM A/B test: straight/incumbent guide vs VOD-traced Zeni guide."""
    from retro_harness.env import read_state_bytes
    from super_metroid.dev.common import make_dev_env
    from super_metroid.routes.skills.beam import BeamSpec

    rep = json.loads(stem.with_suffix(".json").read_text())
    actions = np.load(stem.with_suffix(".npz"))["actions"]
    rows = rep["rows"]
    row_info = rows[row_num]
    room_id = int(row_info["room"], 16)
    dest_room = int(row_info["to_room"], 16)
    room_name = str(row_info["name"])
    incumbent_row_f = int(row_info["frames"])
    start_f = sum(int(r["frames"]) for r in rows[:row_num])

    comp_path = out_dir / vod_id / f"r{row_num:03d}_{room_id:04X}" / "comparison.json"
    if not comp_path.is_file():
        raise FileNotFoundError(f"Run `trace` for row {row_num} first: missing {comp_path}")
    comp = json.loads(comp_path.read_text())

    st_path = state_dir / f"v4_row_{row_num:03d}_entry.state"
    entry_bytes = read_state_bytes(st_path)

    env = make_dev_env()
    env.reset()
    try:
        # Measure incumbent entry/exit/leave contract bit-exact
        env.em.set_state(entry_bytes)
        env.data.update_ram()
        m0 = env.data.memory.blocks[0x7E0000]
        u16 = lambda m, a: int(m[a]) | (int(m[a + 1]) << 8)
        entry_xy = (u16(m0, 0xAF6), u16(m0, 0xAFA))
        entry_hp = u16(m0, 0x9C2)
        entry_res = {
            "hp": entry_hp,
            "missiles": u16(m0, 0x9C6),
            "supers": u16(m0, 0x9CA),
            "power_bombs": u16(m0, 0x9CE),
        }
        inc_pts: list[tuple[int, int]] = [entry_xy]
        exit_xy = entry_xy
        inc_door_f = incumbent_row_f
        for t in range(incumbent_row_f):
            env.step(actions[start_f + t])
            m = env.data.memory.blocks[0x7E0000]
            gs = u16(m, 0x998)
            rm = u16(m, 0x79B)
            if gs == 8 and rm == room_id:
                exit_xy = (u16(m, 0xAF6), u16(m, 0xAFA))
                if t % 6 == 0:
                    inc_pts.append(exit_xy)
            elif inc_door_f == incumbent_row_f and (gs in (9, 10, 11) or rm != room_id):
                inc_door_f = t + 1
        mf = env.data.memory.blocks[0x7E0000]
        inc_leave = {
            "hp": u16(mf, 0x9C2),
            "missiles": u16(mf, 0x9C6),
            "supers": u16(mf, 0x9CA),
            "power_bombs": u16(mf, 0x9CE),
        }

        max_dmg = max(0, entry_hp - inc_leave["hp"])
        goal_x = (max(0, exit_xy[0] - 40), exit_xy[0] + 40)
        goal_y = (max(0, exit_xy[1] - 48), exit_xy[1] + 48)
        chords = _chords_from_vod_comparison(comp)
        max_f = min(max(inc_door_f + 60, 420), 960)

        straight_guide = _anchor_guide([entry_xy, exit_xy], entry_xy, exit_xy)
        ours_guide = _anchor_guide(inc_pts, entry_xy, exit_xy)
        zeni_guide = _anchor_guide(comp["beam_guide_xy"], entry_xy, exit_xy)

        # Guard preserved Supers/PBs so beam search switches weapons instead of wasting ammo
        # Keep watch compact (selected weapon only) so beam cells do not explode
        goal_words_list: list[tuple[int, int, int]] = []
        watch_list: list[tuple[int, int]] = []
        if entry_res["supers"] > 0 and inc_leave["supers"] >= entry_res["supers"]:
            goal_words_list.append((0x09CA, 1, entry_res["supers"]))
            watch_list.append((0x09D2, 1))
        if entry_res["power_bombs"] > 0 and inc_leave["power_bombs"] >= entry_res["power_bombs"]:
            goal_words_list.append((0x09CE, 1, entry_res["power_bombs"]))
            if (0x09D2, 1) not in watch_list:
                watch_list.append((0x09D2, 1))

        # Common BeamSpec budget across all 3 arms so the A/B comparison is strictly apples-to-apples
        def _mk_spec(guide: tuple[tuple[int, int], ...]) -> BeamSpec:
            return BeamSpec(
                room=room_id,
                guide=guide,
                chords=chords,
                goal="door",
                goal_x=goal_x,
                goal_y=goal_y,
                goal_words=tuple(goal_words_list),
                watch=tuple(watch_list),
                chunk=chunk,
                width=width,
                tube=72.0,
                max_damage=max_dmg,
                no_damage=(max_dmg == 0),
                max_frames=max_f,
                extra_frames=12,
                jobs=jobs,
                smooth=False,
            )

        arm_straight = _eval_beam_arm(env, entry_bytes, _mk_spec(straight_guide), dest_room, inc_leave, keep=3)
        print(f"    [R{row_num:03d}] straight: found={arm_straight['found']} f={arm_straight.get('settled_frames')} ok={arm_straight.get('contract_ok')} ({arm_straight['search_s']}s)", flush=True)
        arm_ours = _eval_beam_arm(env, entry_bytes, _mk_spec(ours_guide), dest_room, inc_leave, keep=3)
        print(f"    [R{row_num:03d}] ours_g:   found={arm_ours['found']} f={arm_ours.get('settled_frames')} ok={arm_ours.get('contract_ok')} ({arm_ours['search_s']}s)", flush=True)
        arm_zeni = _eval_beam_arm(env, entry_bytes, _mk_spec(zeni_guide), dest_room, inc_leave, keep=3)
        print(f"    [R{row_num:03d}] zeni_g:   found={arm_zeni['found']} f={arm_zeni.get('settled_frames')} ok={arm_zeni.get('contract_ok')} ({arm_zeni['search_s']}s)", flush=True)

        # Verify offset generalization (0, 3, 7, 13) when Zeni arm beats incumbent cleanly
        offset_results: list[dict[str, Any]] = []
        if arm_zeni.get("contract_ok") and arm_zeni["settled_frames"] < incumbent_row_f:
            z_spec = _mk_spec(zeni_guide)
            for off in test_offsets:
                if off == 0:
                    offset_results.append({
                        "offset": 0,
                        "settled_frames": arm_zeni["settled_frames"],
                        "door_frames": arm_zeni["door_frames"],
                        "contract_ok": True,
                        "resources": arm_zeni["resources"],
                    })
                    continue
                r_off = _eval_beam_arm(env, entry_bytes, z_spec, dest_room, inc_leave, offset=off, keep=3)
                offset_results.append({
                    "offset": off,
                    "found": r_off["found"],
                    "settled_frames": r_off.get("settled_frames"),
                    "door_frames": r_off.get("door_frames"),
                    "contract_ok": r_off.get("contract_ok", False),
                    "resources": r_off.get("resources"),
                })

            # Save winning offset-0 tape for downstream splice inspection
            win_dir = out_dir / "ab_wins"
            win_dir.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(
                win_dir / f"r{row_num:03d}_{room_id:04X}_zeni_guide_tape.npz",
                actions=arm_zeni["actions"],
            )
    finally:
        env.close()

    def _strip(arm: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in arm.items() if k != "actions"}

    best_arm = "incumbent"
    best_f = incumbent_row_f
    for name, arm in (("straight", arm_straight), ("ours_guide", arm_ours), ("zeni_guide", arm_zeni)):
        if arm.get("contract_ok") and arm["settled_frames"] < best_f:
            best_f = arm["settled_frames"]
            best_arm = name

    out = {
        "row": row_num,
        "room_id": f"0x{room_id:04X}",
        "dest_room": f"0x{dest_room:04X}",
        "room_name": room_name,
        "vod_id": vod_id,
        "incumbent_row_f": incumbent_row_f,
        "incumbent_door_f": inc_door_f,
        "incumbent_leave": inc_leave,
        "zeni_vod_play_f": comp["zeni_play_f"],
        "winner": best_arm,
        "gain_vs_incumbent_f": incumbent_row_f - best_f,
        "zeni_vs_incumbent_f": (
            incumbent_row_f - arm_zeni["settled_frames"]
            if arm_zeni.get("contract_ok")
            else None
        ),
        "arms": {
            "straight": _strip(arm_straight),
            "ours_guide": _strip(arm_ours),
            "zeni_guide": _strip(arm_zeni),
        },
        "zeni_offsets": offset_results,
    }
    res_dir = out_dir / "ab_results"
    res_dir.mkdir(parents=True, exist_ok=True)
    (res_dir / f"r{row_num:03d}_{room_id:04X}_ab.json").write_text(json.dumps(out, indent=2) + "\n")
    return out


# ---------------------------------------------------------------------------
# 6. CLI Entrypoint
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m super_metroid.review.vod_trace", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("focus", help="find PRKD rooms >10% slower than Zeni WR")
    p.add_argument("--stem", type=Path, default=None)
    p.add_argument("--min-pct", type=float, default=10.0, help="percent slower threshold (default 10)")
    p.add_argument("--include-faster", action="store_true")
    p.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)

    p = sub.add_parser("dataset", help="generate emulator training dataset from our PRKD run")
    p.add_argument("--stem", type=Path, default=DEFAULT_PRKD_STEM)
    p.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    p.add_argument("--out", type=Path, default=DEFAULT_DATASET_PATH)
    p.add_argument("--stride", type=int, default=5)
    p.add_argument("--max-per-row", type=int, default=260)
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--max-rows", type=int, default=None)

    p = sub.add_parser("train", help="train SamusLocatorNet + PoseButtonNet on GPU")
    p.add_argument("--dataset", type=Path, default=DEFAULT_DATASET_PATH)
    p.add_argument("--ckpt", type=Path, default=DEFAULT_CKPT_PATH)
    p.add_argument("--loc-epochs", type=int, default=12)
    p.add_argument("--pose-epochs", type=int, default=14)
    p.add_argument("--batch-size", type=int, default=128)
    p.add_argument("--lr", type=float, default=2e-3)

    p = sub.add_parser("calibrate-offset", help="estimate input-display frame lag on a VOD")
    p.add_argument("--vod", required=True, help="VOD id (dbDYK6db_uo, NmMx9s-77Qo) or manifest JSON")
    p.add_argument("--ckpt", type=Path, default=DEFAULT_CKPT_PATH)
    p.add_argument("--rows", default="13,35,41,51,70,100,126,154")
    p.add_argument("--max-lag", type=int, default=15)
    p.add_argument("--out", type=Path, default=None)

    p = sub.add_parser("trace", help="trace & compare focus rooms on a downloaded reference VOD")
    p.add_argument("--vod", default="dbDYK6db_uo", help="VOD id or manifest JSON")
    p.add_argument("--stem", type=Path, default=DEFAULT_PRKD_STEM)
    p.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    p.add_argument("--ckpt", type=Path, default=DEFAULT_CKPT_PATH)
    p.add_argument("--rows", default="", help="comma-separated PRKD rows (e.g. 41,51,70,100); empty = top focus rooms")
    p.add_argument("--top", type=int, default=15, help="number of top >10%% focus rooms when --rows is empty")
    p.add_argument("--category", default="", help="optional focus category filter (movement_short, movement_long, boss, farm_detour)")
    p.add_argument("--min-pct", type=float, default=10.0)
    p.add_argument("--button-offset", type=int, default=None, help="explicit button lag; omit to auto-calibrate")
    p.add_argument("--no-plot", action="store_true")
    p.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)

    p = sub.add_parser("ab-test", help="ROM A/B test VOD-traced Zeni guides vs baseline beam search")
    p.add_argument("--vod", default="dbDYK6db_uo")
    p.add_argument("--rows", required=True, help="comma-separated PRKD rows (e.g. 165,154,162,139,148)")
    p.add_argument("--stem", type=Path, default=DEFAULT_PRKD_STEM)
    p.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    p.add_argument("--width", type=int, default=96)
    p.add_argument("--chunk", type=int, default=6)
    p.add_argument("--jobs", type=int, default=8)
    p.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)

    args = ap.parse_args(argv)

    if args.cmd == "focus":
        rep = find_focus_rooms(
            stem=args.stem,
            min_pct=args.min_pct / 100.0,
            include_faster=args.include_faster,
            out_dir=args.out_dir,
        )
        print(
            f"[focus] {rep['focus_count']}/{rep['total_rooms']} rooms >{args.min_pct:.0f}% diff: "
            f"+{rep['focus_loss_f']:,}f (+{rep['focus_loss_s']:.1f}s, {rep['focus_share_of_gap_pct']:.1f}% of gap)"
        )
        for cat, st in sorted(rep["by_category"].items(), key=lambda kv: -kv[1]["loss_f"]):
            print(f"  {cat:16s}: {st['count']:3d} rooms  +{st['loss_f']:6,d}f (+{st['loss_s']:5.1f}s)")
        print(f"  wrote {args.out_dir / 'focus_rooms.md'}")
        return 0

    if args.cmd == "dataset":
        summary = generate_training_dataset(
            stem=args.stem,
            state_dir=args.state_dir,
            out_path=args.out,
            stride=args.stride,
            max_per_row=args.max_per_row,
            workers=args.workers,
            max_rows=args.max_rows,
        )
        print(json.dumps(summary, indent=2))
        return 0

    if args.cmd == "train":
        metrics = train_models(
            dataset_path=args.dataset,
            ckpt_path=args.ckpt,
            loc_epochs=args.loc_epochs,
            pose_epochs=args.pose_epochs,
            batch_size=args.batch_size,
            lr=args.lr,
        )
        print(json.dumps(metrics["pose_btn_val"], indent=2))
        return 0

    if args.cmd == "calibrate-offset":
        vod = load_vod_source(args.vod)
        clf = VodFrameClassifier(args.ckpt)
        rows = tuple(int(x.strip()) for x in args.rows.split(",") if x.strip())
        res = calibrate_vod_button_offset(vod, clf, sample_rows=rows, max_lag=args.max_lag)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(res, indent=2) + "\n")
        print(json.dumps({k: v for k, v in res.items() if k != "per_lag"}, indent=2))
        return 0

    if args.cmd == "trace":
        t0 = time.time()
        vod = load_vod_source(args.vod)
        clf = VodFrameClassifier(args.ckpt)

        if args.rows:
            target_rows = [int(x.strip()) for x in args.rows.split(",") if x.strip()]
        else:
            focus_rep = find_focus_rooms(stem=args.stem, min_pct=args.min_pct / 100.0, out_dir=args.out_dir)
            pool = focus_rep["focus_rooms"]
            if args.category:
                pool = [r for r in pool if r["category"] == args.category]
            aligned = vod.aligned_splits()
            target_rows = [int(r["row"]) for r in pool if int(r["row"]) in aligned][: args.top]

        args.out_dir.mkdir(parents=True, exist_ok=True)

        if args.button_offset is None and vod.config.get("button_mode", "none") != "none":
            cal = calibrate_vod_button_offset(vod, clf)
            btn_offset = int(cal.get("best_lag", 0))
            print(
                f"[offset] auto-calibrated {vod.video_id}: best_lag={btn_offset:+d}f "
                f"(score={cal.get('best_score', 0.0):.4f} vs lag0={cal.get('lag_zero_score', 0.0):.4f})",
                flush=True,
            )
            args.out_dir.mkdir(parents=True, exist_ok=True)
            (args.out_dir / f"{vod.video_id}_offset_calibration.json").write_text(
                json.dumps(cal, indent=2) + "\n"
            )
        else:
            btn_offset = int(args.button_offset or 0)

        summaries: list[dict[str, Any]] = []
        for rn in target_rows:
            try:
                res = trace_vod_room(
                    vod,
                    rn,
                    clf,
                    our_stem=args.stem,
                    state_dir=args.state_dir,
                    button_offset=btn_offset,
                    out_dir=args.out_dir,
                    save_plot=not args.no_plot,
                )
                summaries.append(res)
                print(
                    f"  R{rn:03d} {res['room_name']:28s} ours={res['ours_play_f']:4d}f "
                    f"vod={res['zeni_play_f']:4d}f diff={res['diff_play_f']:+5d}f "
                    f"dist={res['ours_dist_px']:5.0f}/{res['zeni_dist_px']:5.0f}px "
                    f"div={res['spatial_divergence']['mean_px']:4.1f}px "
                    f"cam_hits={res['camera_tracking']['mosaic_hits']:2d} "
                    f"tags={','.join(res['diagnosis'])}",
                    flush=True,
                )
            except Exception as exc:
                print(f"  R{rn:03d} FAILED: {exc}", flush=True)

        summary_path = args.out_dir / f"{vod.video_id}_trace_summary.json"
        summary_path.write_text(
            json.dumps(
                {
                    "vod_id": vod.video_id,
                    "vod_label": vod.label,
                    "button_offset": btn_offset,
                    "elapsed_s": round(time.time() - t0, 2),
                    "traced_count": len(summaries),
                    "rooms": summaries,
                },
                indent=2,
            )
            + "\n"
        )
        md_lines = [
            f"# VOD Path Comparison Report — {vod.label} (`{vod.video_id}`)",
            "",
            f"- **Traced rooms:** {len(summaries)} (button offset `{btn_offset:+d}f`)",
            "",
            "| Row | Room | Ours (f) | VOD (f) | Diff (f) | Distance Ours/VOD (px) | Spatial Div | Mosaic Hits | Diagnosis |",
            "|---:|---|---:|---:|---:|---|---:|---:|---|",
        ]
        for s in sorted(summaries, key=lambda r: -r["diff_play_f"]):
            md_lines.append(
                f"| R{s['row']:03d} | {s['room_name']} (`{s['room_id']}`) | {s['ours_play_f']} | "
                f"{s['zeni_play_f']} | {s['diff_play_f']:+d} | "
                f"{s['ours_dist_px']:.0f} / {s['zeni_dist_px']:.0f} | "
                f"{s['spatial_divergence']['mean_px']:.1f}px | "
                f"{s['camera_tracking']['mosaic_hits']} | {', '.join(s['diagnosis'])} |"
            )
        md_path = args.out_dir / f"{vod.video_id}_bot_report.md"
        md_path.write_text("\n".join(md_lines) + "\n")
        print(f"[trace] done {len(summaries)} rooms in {time.time()-t0:.1f}s -> {summary_path} & {md_path}")
        return 0 if summaries else 1

    if args.cmd == "ab-test":
        target_rows = [int(x.strip()) for x in args.rows.split(",") if x.strip()]
        results: list[dict[str, Any]] = []
        for rn in target_rows:
            r = ab_test_vod_guide(
                rn,
                vod_id=args.vod,
                stem=args.stem,
                state_dir=args.state_dir,
                out_dir=args.out_dir,
                width=args.width,
                chunk=args.chunk,
                jobs=args.jobs,
            )
            results.append(r)
            def _fmt(a: dict[str, Any]) -> str:
                if not a.get("found"):
                    return "MISS"
                tag = "" if a.get("contract_ok") else "!"
                return f"{a['settled_frames']}f{tag}"
            off_ok = sum(1 for o in r["zeni_offsets"] if o.get("contract_ok"))
            off_tot = len(r["zeni_offsets"])
            print(
                f"  R{rn:03d} {r['room_name']:26s} inc={r['incumbent_row_f']:4d}f | "
                f"straight={_fmt(r['arms']['straight']):7s} "
                f"ours_g={_fmt(r['arms']['ours_guide']):7s} "
                f"zeni_g={_fmt(r['arms']['zeni_guide']):7s} | "
                f"gain={r['gain_vs_incumbent_f']:+4d}f ({r['winner']}) "
                f"offsets={off_ok}/{off_tot}",
                flush=True,
            )
        summary_p = args.out_dir / "ab_results" / f"{args.vod}_ab_summary.json"
        summary_p.parent.mkdir(parents=True, exist_ok=True)
        summary_p.write_text(json.dumps(results, indent=2) + "\n")
        print(f"[ab-test] wrote {summary_p}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
