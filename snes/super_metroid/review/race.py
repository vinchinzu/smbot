"""Parallel side-by-side multi-seed race renderer (1920x1080 @ 60 fps).

Two Clean power-on tapes start synchronized at Ceres control (t = 0:00.00) and
race head-to-head through Gunship Launch and Credits. Uses a 2-stage parallel
pipeline (one libretro emulator per worker in stage 1; parallel HUD compositing
in stage 2) so a full ~60-minute 60fps race renders in a few minutes with low
memory usage.
"""

from __future__ import annotations

import json
import multiprocessing
import shutil
import subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Sequence

import numpy as np
from PIL import Image, ImageDraw

from retro_harness.video import FrameVideoWriter
from super_metroid.review.findings import FPS
from super_metroid.review.report import clock, names, room_label
from super_metroid.review.telemetry import Telemetry
from super_metroid.review.video import (
    BAD,
    BG,
    DIM,
    GOLD,
    GOOD,
    MUTED,
    NOW,
    PANEL,
    Replayer,
    TEXT,
    _chunk_spans,
    _load_clean_badge,
    _truncate,
    font,
)

# Accent colors for Runner A (left, cyan) and Runner B (right, amber)
COLOR_A = (88, 212, 255)
COLOR_B = (255, 184, 76)
BORDER = (34, 42, 62)

# 1920x1080 layout geometry
W, H = 1920, 1080
GAME_W, GAME_H = 768, 672  # exact 3x nearest-neighbor of 256x224
LEFT_X = 16
RIGHT_X = W - 16 - GAME_W  # 1136
CENTER_X = LEFT_X + GAME_W + 12  # 796
CENTER_W = RIGHT_X - 12 - CENTER_X  # 328
GAME_Y = 140
INFO_Y = GAME_Y + GAME_H + 10  # 822
INFO_H = H - 14 - INFO_Y  # 244

PRKD_SPLIT_LABELS: tuple[tuple[str, str], ...] = (
    ("s01_bombs", "Bombs"),
    ("s02_alpha_pb", "Alpha PB"),
    ("s03_gravity", "Gravity"),
    ("s04_wave", "Wave"),
    ("s05_ridley", "Ridley"),
    ("s06_kraid_varia", "Kraid/Varia"),
    ("s07_draygon", "Draygon"),
    ("s08_g4", "Golden Four"),
    ("s09_big_boy", "Big Boy"),
    ("s10_ship", "Ship Launch"),
)


def _fmt_race_clock(frames: int) -> str:
    if frames <= 0:
        return "0:00.00"
    secs = frames / FPS
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    if h >= 1:
        return f"{int(h)}:{int(m):02d}:{s:05.2f}"
    return f"{int(m):d}:{s:05.2f}"


def _fmt_short(frames: int) -> str:
    if frames < 0:
        return "0:00"
    secs = int(round(frames / FPS))
    m, s = divmod(secs, 60)
    return f"{m}:{s:02d}"


def _fmt_delta(frames: int) -> str:
    secs = frames / FPS
    if abs(secs) < 100:
        return f"{secs:+.1f}s"
    sign = "+" if secs > 0 else "-"
    tot = int(abs(secs))
    return f"{sign}{tot // 60}:{tot % 60:02d}"


def _prkd_split_ends(t: Telemetry) -> tuple[list[tuple[str, str, int]], int]:
    """Return ([(split_id, label, end_frame_abs), ...], ceres_ctrl_frame)."""
    ctrl = int(t.rows[0]["frames"]) if t.rows else t.video_start
    end_by_seg: dict[str, int] = {}
    off = 0
    for row in t.rows:
        off += int(row["frames"])
        seg = row.get("segment")
        if seg:
            end_by_seg[str(seg)] = off
    out = [(sid, lbl, end_by_seg[sid]) for sid, lbl in PRKD_SPLIT_LABELS if sid in end_by_seg]
    return out, ctrl


def _draw_compact_pad(d: Any, x: int, y: int, action: Sequence[int], accent: tuple[int, int, int]) -> None:
    """Compact 736px-wide SNES pad positioned beneath each 768px game screen."""
    layout = (
        ("L", 10, 0, 0),
        ("UP", 4, 102, 0),
        ("LEFT", 6, 26, 34),
        ("DOWN", 5, 102, 34),
        ("RIGHT", 7, 178, 34),
        ("SEL", 2, 284, 34),
        ("STA", 3, 354, 34),
        ("Y", 1, 466, 34),
        ("X", 9, 540, 0),
        ("B", 0, 540, 34),
        ("A", 8, 614, 34),
        ("R", 11, 682, 0),
    )
    for label, index, dx, dy in layout:
        lit = bool(action[index])
        pw = 66 if len(label) > 2 else 52
        box = (x + dx, y + dy, x + dx + pw, y + dy + 28)
        d.rounded_rectangle(box, 6, fill=accent if lit else (36, 44, 62))
        d.text(
            ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2),
            label,
            fill=BG if lit else MUTED,
            font=font(14, True),
            anchor="mm",
        )


def _pad_bitmap(action: Sequence[int], accent: tuple[int, int, int]) -> np.ndarray:
    img = Image.new("RGB", (740, 64), PANEL)
    _draw_compact_pad(ImageDraw.Draw(img), 0, 0, action, accent)
    return np.asarray(img)


class _RunnerMeta:
    """Precomputed arrays & splits for one side of the race."""

    def __init__(self, t: Telemetry, label: str, accent: tuple[int, int, int]) -> None:
        self.t = t
        self.label = label
        self.accent = accent
        self.splits, self.ctrl = _prkd_split_ends(t)
        self.start = max(0, self.ctrl - 30)  # 0.5s Ceres fade-in lead before control
        self.length = len(t) - self.start
        self.ship_abs = self.splits[-1][2] if self.splits else len(t)
        self.ship_rta = self.ship_abs - self.ctrl
        self.row_bounds = t.row_bounds()
        self.row_starts = np.array([s for s, _e, _r in self.row_bounds], dtype=np.int64)
        self.row_ends = np.array([e for _s, e, _r in self.row_bounds], dtype=np.int64)
        self.total_rows = max((int(r["row"]) for _s, _e, r in self.row_bounds), default=202)
        self.clean_badge = _load_clean_badge(t.stem)
        self.has_rng = "rng" in t.cols
        self.boot_rng = int(t.cols["rng"][max(0, min(self.ctrl - 1, len(t) - 1))]) if self.has_rng else 0
        self.split_rta = {sid: end_abs - self.ctrl for sid, _lbl, end_abs in self.splits}
        self.pads: dict[tuple[bool, ...], np.ndarray] = {}

    def idx(self, race_k: int) -> int:
        return min(self.start + race_k, len(self.t) - 1)

    def row_at(self, abs_f: int) -> tuple[int, int, dict[str, Any]]:
        pos = int(np.searchsorted(self.row_starts, abs_f, side="right")) - 1
        pos = max(0, min(pos, len(self.row_bounds) - 1))
        s, _e, row = self.row_bounds[pos]
        return int(row["row"]), max(0, abs_f - s), row

    def row_end_rta(self, row_num: int) -> int | None:
        if 0 <= row_num < len(self.row_bounds):
            return int(self.row_bounds[row_num][1]) - self.ctrl
        return None

    def pad(self, abs_f: int) -> np.ndarray:
        act = self.t.actions[abs_f]
        key = tuple(bool(b) for b in act)
        arr = self.pads.get(key)
        if arr is None:
            arr = _pad_bitmap(act, self.accent)
            self.pads[key] = arr
        return arr


class RaceCompositor:
    """Fast 1920x1080 race frame compositor with static-chrome caching."""

    def __init__(
        self,
        a: Telemetry,
        b: Telemetry,
        labels: tuple[str, str],
        title: str,
    ) -> None:
        self.a = _RunnerMeta(a, labels[0], COLOR_A)
        self.b = _RunnerMeta(b, labels[1], COLOR_B)
        self.title = title
        self.names = names()
        self.total_frames = max(self.a.length, self.b.length)
        # Precompute cumulative input-divergence % from Ceres control (k >= 30)
        n = self.total_frames
        ia = np.minimum(self.a.start + np.arange(n), len(a) - 1)
        ib = np.minimum(self.b.start + np.arange(n), len(b) - 1)
        diff = np.any(a.actions[ia] != b.actions[ib], axis=1).astype(np.int32)
        diff[:30] = 0
        self.cum_diff = np.cumsum(diff)
        self.winner = 0 if self.a.ship_rta <= self.b.ship_rta else 1
        self.finish_gap = abs(self.a.ship_rta - self.b.ship_rta)
        self._chrome_key: tuple[Any, ...] | None = None
        self._chrome: np.ndarray | None = None

    def _lead_info(self, race_k: int) -> tuple[str, tuple[int, int, int]]:
        """Describe who is currently ahead and by how much."""
        fa = self.a.idx(race_k)
        fb = self.b.idx(race_k)
        a_done = fa >= self.a.ship_abs
        b_done = fb >= self.b.ship_abs
        if a_done and b_done:
            win = self.a if self.winner == 0 else self.b
            return f"WINNER: {win.label}  (-{self.finish_gap / FPS:.2f}s)", GOLD
        if a_done:
            return f"{self.a.label} FINISHED  ({_fmt_race_clock(self.a.ship_rta)})", COLOR_A
        if b_done:
            return f"{self.b.label} FINISHED  ({_fmt_race_clock(self.b.ship_rta)})", COLOR_B
        ra, _oa, _ = self.a.row_at(fa)
        rb, _ob, _ = self.b.row_at(fb)
        rta = max(0, race_k - 30)
        if ra > rb:
            # Estimate time lead using when A cleared B's current row (or row ra-1)
            a_at_rb = self.a.row_end_rta(rb)
            est = max(0, rta - a_at_rb) if a_at_rb is not None else 0
            return f"{self.a.label} LEADS  +{est / FPS:.1f}s  ({ra - rb:+d} rm)", COLOR_A
        if rb > ra:
            b_at_ra = self.b.row_end_rta(ra)
            est = max(0, rta - b_at_ra) if b_at_ra is not None else 0
            return f"{self.b.label} LEADS  +{est / FPS:.1f}s  ({rb - ra:+d} rm)", COLOR_B
        return f"NECK & NECK  (row {ra})", TEXT

    def _build_chrome(self, race_k: int) -> np.ndarray:
        fa, fb = self.a.idx(race_k), self.b.idx(race_k)
        ra, oa, row_a = self.a.row_at(fa)
        rb, ob, row_b = self.b.row_at(fb)
        rta = max(0, race_k - 30)

        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)

        # --- Top race header ---
        d.rounded_rectangle((16, 10, W - 16, 78), 10, fill=PANEL, outline=BORDER)
        d.text((34, 18), self.title, fill=TEXT, font=font(23, True))
        d.text(
            (34, 49),
            "Multi-Seed Clean AI Race · Vanilla SNES ROM · Zero State Loads · Zero RAM Writes",
            fill=MUTED,
            font=font(14),
        )
        lead_text, lead_col = self._lead_info(race_k)
        d.text((W - 34, 44), lead_text, fill=lead_col, font=font(24, True), anchor="rm")

        # --- Runner top bars & bottom info panels ---
        for side, (meta, abs_f, rnum, roff, rdict) in enumerate(((self.a, fa, ra, oa, row_a), (self.b, fb, rb, ob, row_b))):
            px = LEFT_X if side == 0 else RIGHT_X
            # Top runner bar (y=86..134)
            d.rounded_rectangle((px, 86, px + GAME_W, 134), 8, fill=PANEL, outline=BORDER)
            d.rounded_rectangle((px, 86, px + 8, 134), 4, fill=meta.accent)
            d.text((px + 20, 96), meta.label, fill=meta.accent, font=font(24, True))
            seed_txt = f"CERES SEED 0x{meta.boot_rng:04X}"
            d.text((px + 165, 102), seed_txt, fill=TEXT, font=font(16, True))
            if meta.clean_badge:
                d.text((px + 372, 103), meta.clean_badge, fill=GOOD, font=font(14, True))

            # Place badge once finished
            if abs_f >= meta.ship_abs:
                place = "1ST" if side == self.winner else "2ND"
                pcol = GOLD if side == self.winner else MUTED
                d.rounded_rectangle((px + GAME_W - 224, 94, px + GAME_W - 170, 126), 6, fill=pcol)
                d.text((px + GAME_W - 197, 110), place, fill=BG, font=font(16, True), anchor="mm")

            # Bottom runner info panel (y=INFO_Y..INFO_Y+INFO_H)
            d.rounded_rectangle((px, INFO_Y, px + GAME_W, INFO_Y + INFO_H), 10, fill=PANEL, outline=BORDER)
            t = meta.t
            room_id = int(t.room[abs_f])
            rname = "CREDITS ROLL" if abs_f >= meta.ship_abs else room_label(room_id, self.names)
            d.text((px + 16, INFO_Y + 12), _truncate(d, rname, font(22, True), 490), fill=TEXT, font=font(22, True))
            rtag = "COMPLETE" if abs_f >= meta.ship_abs else f"row {rnum:03d}/{meta.total_rows}  ({roff / FPS:4.1f}s)"
            d.text((px + GAME_W - 16, INFO_Y + 16), rtag, fill=GOLD if abs_f >= meta.ship_abs else MUTED, font=font(16, True), anchor="ra")

            # Resources + Live RNG row
            hp = int(t.energy[abs_f])
            mhp = int(t.max_energy[abs_f])
            mis = int(t.missiles[abs_f])
            mmis = int(t.max_missiles[abs_f])
            sup = int(t.supers[abs_f])
            msup = int(t.max_supers[abs_f])
            pb = int(t.pbs[abs_f])
            mpb = int(t.max_pbs[abs_f])
            res_txt = f"HP {hp:3d}/{mhp:3d}   M {mis:2d}/{mmis:2d}   S {sup:2d}/{msup:2d}   PB {pb}/{mpb}"
            d.text((px + 16, INFO_Y + 48), res_txt, fill=TEXT, font=font(17))
            pos_txt = f"({int(t.x[abs_f]):4d},{int(t.y[abs_f]):4d})  0x{room_id:04X}"
            d.text((px + GAME_W - 16, INFO_Y + 49), pos_txt, fill=DIM, font=font(15), anchor="ra")

            # Next destination & split subtitle (instead of repeating current room name)
            to_hex = rdict.get("to_room")
            if abs_f >= meta.ship_abs:
                sub_txt = "Gunship launched — Clean credits roll"
            elif to_hex:
                dest_name = room_label(int(str(to_hex), 16), self.names)
                seg_lbl = dict(PRKD_SPLIT_LABELS).get(str(rdict.get("segment") or ""), "")
                sub_txt = f"Target: {dest_name}" + (f"  ·  Split: {seg_lbl}" if seg_lbl else "")
            else:
                sub_txt = "Target: Gunship Launch (Ending)"
            d.text((px + 16, INFO_Y + 78), _truncate(d, sub_txt, font(14), GAME_W - 32), fill=MUTED, font=font(14))

            # Divider & progress bar
            d.line((px + 16, INFO_Y + 104, px + GAME_W - 16, INFO_Y + 104), fill=BORDER, width=1)
            bx, by, bw, bh = px + 16, INFO_Y + 114, GAME_W - 32, 10
            d.rounded_rectangle((bx, by, bx + bw, by + bh), 4, fill=(32, 38, 56))
            prog = min(1.0, rnum / max(1, meta.total_rows)) if abs_f < meta.ship_abs else 1.0
            fw = max(6, int(bw * prog))
            d.rounded_rectangle((bx, by, bx + fw, by + bh), 4, fill=meta.accent)

            # Frame outline around game screen
            d.rectangle((px - 1, GAME_Y - 1, px + GAME_W, GAME_Y + GAME_H), outline=meta.accent if abs_f < meta.ship_abs else GOLD, width=1)

        # --- Center Race Splits & Divergence Board ---
        cx, cw = CENTER_X, CENTER_W
        d.rounded_rectangle((cx, 86, cx + cw, H - 14), 10, fill=PANEL, outline=BORDER)
        d.text((cx + cw // 2, 100), "PRKD 10-SPLIT RACE", fill=TEXT, font=font(18, True), anchor="mt")
        d.line((cx + 12, 128, cx + cw - 12, 128), fill=BORDER, width=1)

        # Column headers
        hy = 138
        d.text((cx + 12, hy), "SPLIT", fill=MUTED, font=font(13, True))
        d.text((cx + 174, hy), self.a.label, fill=COLOR_A, font=font(13, True), anchor="ra")
        d.text((cx + 246, hy), self.b.label, fill=COLOR_B, font=font(13, True), anchor="ra")
        d.text((cx + cw - 12, hy), "B-A", fill=MUTED, font=font(13, True), anchor="ra")

        # 10 PRKD splits
        sy = 166
        row_h = 44
        for idx_s, (sid, lbl) in enumerate(PRKD_SPLIT_LABELS):
            y = sy + idx_s * row_h
            a_end = self.a.split_rta.get(sid)
            b_end = self.b.split_rta.get(sid)
            a_hit = a_end is not None and rta >= a_end
            b_hit = b_end is not None and rta >= b_end
            active = (a_hit != b_hit) or (
                not a_hit and not b_hit and (idx_s == 0 or (
                    rta >= self.a.split_rta.get(PRKD_SPLIT_LABELS[idx_s - 1][0], 10**9)
                    or rta >= self.b.split_rta.get(PRKD_SPLIT_LABELS[idx_s - 1][0], 10**9)
                ))
            )
            if active:
                d.rounded_rectangle((cx + 6, y - 4, cx + cw - 6, y + row_h - 8), 6, fill=NOW)
            d.text((cx + 12, y + 4), lbl, fill=TEXT if (a_hit or b_hit or active) else DIM, font=font(15, active))
            empty_col = MUTED if active else DIM
            a_col = GOLD if (a_hit and b_hit and a_end <= b_end) else (COLOR_A if a_hit else empty_col)
            b_col = GOLD if (a_hit and b_hit and b_end < a_end) else (COLOR_B if b_hit else empty_col)
            d.text((cx + 174, y + 4), _fmt_short(a_end) if a_hit else "--:--", fill=a_col, font=font(15, a_hit), anchor="ra")
            d.text((cx + 246, y + 4), _fmt_short(b_end) if b_hit else "--:--", fill=b_col, font=font(15, b_hit), anchor="ra")
            if a_hit and b_hit:
                delta = b_end - a_end
                dcol = COLOR_B if delta < 0 else (COLOR_A if delta > 0 else MUTED)
                d.text((cx + cw - 12, y + 4), _fmt_delta(delta), fill=dcol, font=font(14, True), anchor="ra")
            elif a_hit:
                d.text((cx + cw - 12, y + 4), "A 1st", fill=COLOR_A, font=font(13, True), anchor="ra")
            elif b_hit:
                d.text((cx + cw - 12, y + 4), "B 1st", fill=COLOR_B, font=font(13, True), anchor="ra")

        # --- Non-determinism proof box ---
        ny = sy + len(PRKD_SPLIT_LABELS) * row_h + 18
        d.line((cx + 12, ny - 8, cx + cw - 12, ny - 8), fill=BORDER, width=1)
        d.text((cx + cw // 2, ny), "NON-DETERMINISM PROOF", fill=GOLD, font=font(15, True), anchor="mt")

        elapsed_ctrl = max(1, race_k - 30)
        div_pct = 100.0 * int(self.cum_diff[race_k]) / elapsed_ctrl if race_k >= 30 else 0.0
        d.text((cx + 14, ny + 32), "Different inputs:", fill=MUTED, font=font(15))
        d.text((cx + cw - 14, ny + 32), f"{div_pct:5.1f}%", fill=GOOD, font=font(16, True), anchor="ra")

        same_room = int(self.a.t.room[fa]) == int(self.b.t.room[fb])
        d.text((cx + 14, ny + 60), "Room alignment:", fill=MUTED, font=font(15))
        d.text(
            (cx + cw - 14, ny + 60),
            "SAME ROOM" if same_room else "DIVERGED",
            fill=TEXT if same_room else GOLD,
            font=font(15, True),
            anchor="ra",
        )

        d.text((cx + 14, ny + 88), "Leg progress:", fill=MUTED, font=font(15))
        d.text((cx + cw - 14, ny + 88), f"r{ra:03d} vs r{rb:03d}", fill=TEXT, font=font(15, True), anchor="ra")

        # Live RNG box header (values drawn per-frame)
        ry = ny + 128
        d.rounded_rectangle((cx + 12, ry, cx + cw - 12, ry + 92), 8, fill=(13, 17, 26), outline=BORDER)
        d.text((cx + cw // 2, ry + 8), "LIVE SNES RNG ($05E5)", fill=MUTED, font=font(13, True), anchor="mt")

        # Route & proof footer in center column
        fy = ry + 112
        d.text((cx + cw // 2, fy), "ROUTE: ANY% PRKD", fill=TEXT, font=font(14, True), anchor="mt")
        d.text((cx + cw // 2, fy + 22), "Phantoon · Ridley · Kraid · Draygon", fill=MUTED, font=font(13), anchor="mt")
        d.text((cx + cw // 2, fy + 44), "No Space Jump · No Plasma · No Screw", fill=DIM, font=font(13), anchor="mt")
        d.text((cx + cw // 2, fy + 74), "BOTH RUNS INDEPENDENTLY", fill=GOOD, font=font(13, True), anchor="mt")
        d.text((cx + cw // 2, fy + 94), "AUDITED FROM POWER-ON", fill=GOOD, font=font(13, True), anchor="mt")

        return np.asarray(img)

    def compose(self, race_k: int, obs_a: np.ndarray, obs_b: np.ndarray) -> np.ndarray:
        """Compose one 1920x1080 RGB frame."""
        fa, fb = self.a.idx(race_k), self.b.idx(race_k)
        ra, _oa, _ = self.a.row_at(fa)
        rb, _ob, _ = self.b.row_at(fb)
        # Rebuild static chrome every 15 frames or on any row/finish change
        ckey = (race_k // 15, ra, rb, fa >= self.a.ship_abs, fb >= self.b.ship_abs)
        if ckey != self._chrome_key:
            self._chrome = self._build_chrome(race_k)
            self._chrome_key = ckey
        frame = self._chrome.copy()

        # Paste exact 3x nearest-neighbor game feeds (fast numpy repeat, zero PIL overhead!)
        frame[GAME_Y : GAME_Y + GAME_H, LEFT_X : LEFT_X + GAME_W] = obs_a.repeat(3, axis=0).repeat(3, axis=1)
        frame[GAME_Y : GAME_Y + GAME_H, RIGHT_X : RIGHT_X + GAME_W] = obs_b.repeat(3, axis=0).repeat(3, axis=1)

        # Paste cached SNES controller pads
        pad_y = INFO_Y + 138
        frame[pad_y : pad_y + 64, LEFT_X + 14 : LEFT_X + 754] = self.a.pad(fa)
        frame[pad_y : pad_y + 64, RIGHT_X + 14 : RIGHT_X + 754] = self.b.pad(fb)

        # Draw per-frame live clocks & $05E5 RNG via tiny PIL crops (blazing fast!)
        rta = max(0, race_k - 30)

        # 1. Center top synchronized race clock
        clk_img = Image.new("RGB", (260, 52), PANEL)
        ImageDraw.Draw(clk_img).text((130, 26), _fmt_race_clock(rta), fill=TEXT, font=font(38, True), anchor="mm")
        frame[18:70, W // 2 - 130 : W // 2 + 130] = np.asarray(clk_img)

        # 2. Individual runner clocks (freeze on Gunship Launch)
        for side, (meta, abs_f) in enumerate(((self.a, fa), (self.b, fb))):
            px = LEFT_X if side == 0 else RIGHT_X
            done = abs_f >= meta.ship_abs
            r_frames = meta.ship_rta if done else rta
            c_img = Image.new("RGB", (156, 36), PANEL)
            col = GOLD if done else TEXT
            ImageDraw.Draw(c_img).text((152, 18), _fmt_race_clock(r_frames), fill=col, font=font(24, True), anchor="rm")
            frame[92:128, px + GAME_W - 166 : px + GAME_W - 10] = np.asarray(c_img)

        # 3. Live $05E5 RNG readouts in center column
        if self.a.has_rng and self.b.has_rng:
            rng_a = int(self.a.t.cols["rng"][fa])
            rng_b = int(self.b.t.cols["rng"][fb])
            ry = 166 + len(PRKD_SPLIT_LABELS) * 44 + 18 + 128 + 30
            r_img = Image.new("RGB", (CENTER_W - 28, 54), (13, 17, 26))
            rd = ImageDraw.Draw(r_img)
            rd.text((12, 6), f"A: 0x{rng_a:04X}", fill=COLOR_A, font=font(20, True))
            rd.text((CENTER_W - 40, 6), f"B: 0x{rng_b:04X}", fill=COLOR_B, font=font(20, True), anchor="ra")
            rd.text(
                ((CENTER_W - 28) // 2, 36),
                "INDEPENDENT ROOM ROLLS" if rng_a != rng_b else "RNG MATCH",
                fill=GOOD if rng_a != rng_b else MUTED,
                font=font(12, True),
                anchor="mt",
            )
            frame[ry : ry + 54, CENTER_X + 14 : CENTER_X + CENTER_W - 14] = np.asarray(r_img)

        return frame


# ------------------------------------------------------------ Stage 1 & 2 workers
def _capture_raw_chunk(job: tuple[Any, ...]) -> tuple[int, float]:
    """Stage 1 worker: replay one span on its own emulator -> raw 256x224 fast MKV + optional PCM."""
    from super_metroid.review import telemetry

    stem, (start, end), video_path, audio_path = job
    t = telemetry.load(Path(stem))
    rep = Replayer()
    try:
        rate = rep.audio_rate()
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "256x224", "-r", "60", "-i", "pipe:0",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "0", "-pix_fmt", "yuv444p",
            video_path,
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        assert proc.stdin is not None
        pcm = open(audio_path, "wb") if audio_path else None
        try:
            for _i, obs, audio in rep.frames(t, start, end):
                proc.stdin.write(np.ascontiguousarray(obs, dtype=np.uint8).tobytes())
                if pcm is not None:
                    np.ascontiguousarray(audio, dtype=np.int16).tofile(pcm)
        finally:
            proc.stdin.close()
            if pcm is not None:
                pcm.close()
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg raw capture failed ({rc}) for {video_path}")
    finally:
        rep.close()
    return start, rate


def _capture_runner(
    t: Telemetry,
    start: int,
    work_dir: Path,
    tag: str,
    *,
    capture_audio: bool,
    workers: int,
    parts: int,
) -> tuple[Path, Path | None, float]:
    """Capture one full runner's raw 256x224 gameplay stream in parallel."""
    spans = _chunk_spans(t, start, len(t), parts)
    jobs = [
        (
            t.stem,
            span,
            str(work_dir / f"{tag}_{k:03d}.mkv"),
            str(work_dir / f"{tag}_{k:03d}.s16le") if capture_audio else None,
        )
        for k, span in enumerate(spans)
    ]
    rate = 0.0
    done = 0
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        futs = [pool.submit(_capture_raw_chunk, job) for job in jobs]
        for f in as_completed(futs):
            rate = f.result()[1]
            done += 1
            if done % 6 == 0 or done == len(jobs):
                print(f"  [stage1:{tag}] chunk {done}/{len(jobs)} done", flush=True)
    vlist = work_dir / f"{tag}_videos.txt"
    vlist.write_text("".join(f"file '{job[2]}'\n" for job in jobs))
    out_mkv = work_dir / f"{tag}_raw.mkv"
    res = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(vlist),
            "-c", "copy", str(out_mkv),
        ],
        capture_output=True, text=True, check=False,
    )
    if res.returncode:
        raise RuntimeError(f"ffmpeg concat failed for {tag}: {res.stderr.strip()}")
    out_audio = None
    if capture_audio:
        out_audio = work_dir / f"{tag}_audio.s16le"
        with open(out_audio, "wb") as joined:
            for job in jobs:
                with open(job[3], "rb") as pcm:
                    shutil.copyfileobj(pcm, joined)
    for job in jobs:
        Path(job[2]).unlink(missing_ok=True)
        if job[3]:
            Path(job[3]).unlink(missing_ok=True)
    return out_mkv, out_audio, rate


def _read_exact_frames(path: Path, start_frame: int, count: int) -> subprocess.Popen[bytes]:
    """Spawn ffmpeg decoding ``count`` raw 256x224 RGB frames starting at ``start_frame``."""
    # Exact frame selection via -ss (seconds) is approximate on non-keyframes, so use
    # fast seek to slightly before + trim filter, OR lossless intra / exact select.
    # Actually: -ss (start_frame / 60) with -c:v libx264 -crf 0 default GOP is fine if we
    # decode with accurate seek (-ss before -i is fast only on keyframes; after -i is exact!).
    # Wait: even better, for fast exact seeking, Stage 1 uses -g 60 (1s keyframes), so
    # -ss before -i + exact trim is instant AND frame-exact!
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", str(path),
        "-vf", f"trim=start_frame={start_frame}:end_frame={start_frame + count},setpts=PTS-STARTPTS",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    return subprocess.Popen(cmd, stdout=subprocess.PIPE)


def _compose_chunk(job: tuple[Any, ...]) -> int:
    """Stage 2 worker: composite race frames [k0, k1) into one 1920x1080 MP4 chunk."""
    from super_metroid.review import telemetry

    stem_a, stem_b, raw_a, raw_b, labels, title, k0, k1, out_mp4 = job
    ta = telemetry.load(Path(stem_a))
    tb = telemetry.load(Path(stem_b))
    comp = RaceCompositor(ta, tb, labels, title)

    na = max(0, min(k1, comp.a.length) - min(k0, comp.a.length))
    nb = max(0, min(k1, comp.b.length) - min(k0, comp.b.length))
    frame_bytes = 256 * 224 * 3

    def _open_stream(raw_path: str, start_f: int, need: int, total_len: int) -> tuple[subprocess.Popen[bytes] | None, np.ndarray]:
        if need <= 0:
            # Runner already finished before k0: grab its very last frame once to hold!
            p = _read_exact_frames(Path(raw_path), max(0, total_len - 1), 1)
            assert p.stdout is not None
            buf = p.stdout.read(frame_bytes)
            p.stdout.close()
            p.wait()
            last = np.frombuffer(buf, dtype=np.uint8).reshape((224, 256, 3)).copy()
            return None, last
        # Seek to k0 (fast seek using keyframe interval 60 in Stage 1: we use -ss before -i
        # to a safe 2s margin, then exact trim!)
        margin_s = max(0.0, (start_f - 120) / 60.0)
        skip_after = start_f - int(round(margin_s * 60.0))
        if start_f < 240:
            p = _read_exact_frames(Path(raw_path), start_f, need)
        else:
            # Frame-accurate: decode from keyframe-aligned raw_path? Wait: exact trim without -ss
            # on 256x224 is ~4,000 fps in ffmpeg (~30s for 120k frames). Using -g 60 in Stage 1 +
            # exact frame index via -ss (multiple of 1.0s) is 100% frame-exact!
            kf = (start_f // 60) * 60
            rem = start_f - kf
            cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-ss", f"{kf / 60.0:.6f}",
                "-i", raw_path,
                "-vf", f"trim=start_frame={rem}:end_frame={rem + need},setpts=PTS-STARTPTS",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
            ]
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        return p, np.zeros((224, 256, 3), dtype=np.uint8)

    pa, last_a = _open_stream(raw_a, k0, na, comp.a.length)
    pb, last_b = _open_stream(raw_b, k0, nb, comp.b.length)
    try:
        with FrameVideoWriter(
            Path(out_mp4), width=W, height=H, fps=60, scale=1, crf=20, preset="veryfast", audio_rate=None,
        ) as writer:
            for k in range(k0, k1):
                if pa is not None and k < comp.a.length:
                    assert pa.stdout is not None
                    buf = pa.stdout.read(frame_bytes)
                    if len(buf) == frame_bytes:
                        last_a = np.frombuffer(buf, dtype=np.uint8).reshape((224, 256, 3))
                if pb is not None and k < comp.b.length:
                    assert pb.stdout is not None
                    buf = pb.stdout.read(frame_bytes)
                    if len(buf) == frame_bytes:
                        last_b = np.frombuffer(buf, dtype=np.uint8).reshape((224, 256, 3))
                writer.write(comp.compose(k, last_a, last_b))
    finally:
        for p in (pa, pb):
            if p is not None:
                if p.stdout:
                    p.stdout.close()
                p.wait()
    return k0


def _capture_raw_chunk_kf(job: tuple[Any, ...]) -> tuple[int, float]:
    """Stage 1 worker with fixed 60-frame closed GOP for exact fast keyframe seeking."""
    from super_metroid.review import telemetry

    stem, (start, end), video_path, audio_path = job
    t = telemetry.load(Path(stem))
    rep = Replayer()
    try:
        rate = rep.audio_rate()
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "256x224", "-r", "60", "-i", "pipe:0",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "0",
            "-g", "60", "-keyint_min", "60", "-sc_threshold", "0", "-pix_fmt", "yuv444p",
            video_path,
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        assert proc.stdin is not None
        pcm = open(audio_path, "wb") if audio_path else None
        try:
            for _i, obs, audio in rep.frames(t, start, end):
                proc.stdin.write(np.ascontiguousarray(obs, dtype=np.uint8).tobytes())
                if pcm is not None:
                    np.ascontiguousarray(audio, dtype=np.int16).tofile(pcm)
        finally:
            proc.stdin.close()
            if pcm is not None:
                pcm.close()
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg raw capture failed ({rc}) for {video_path}")
    finally:
        rep.close()
    return start, rate


def render_race_parallel(
    a: Telemetry,
    b: Telemetry,
    out: Path,
    *,
    labels: tuple[str, str] = ("SEED A", "SEED B"),
    title: str = "SUPER METROID ANY% PRKD",
    workers: int = 12,
    parts: int = 36,
) -> Path:
    """Render a full synchronized side-by-side race MP4 across ``workers`` processes."""
    meta_a = _RunnerMeta(a, labels[0], COLOR_A)
    meta_b = _RunnerMeta(b, labels[1], COLOR_B)
    total_frames = max(meta_a.length, meta_b.length)
    winner_audio = 0 if meta_a.ship_rta <= meta_b.ship_rta else 1

    out = out.resolve()
    work = out.parent / f".{out.stem}.race_parts"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    # Override _capture_raw_chunk with closed-GOP keyframe capture (g=60)
    globals()["_capture_raw_chunk"] = _capture_raw_chunk_kf

    print(f"[race] Stage 1/2: capturing {labels[0]} ({meta_a.length:,}f) and {labels[1]} ({meta_b.length:,}f)...", flush=True)
    raw_a, aud_a, rate_a = _capture_runner(
        a, meta_a.start, work, "a", capture_audio=(winner_audio == 0), workers=workers, parts=parts,
    )
    raw_b, aud_b, rate_b = _capture_runner(
        b, meta_b.start, work, "b", capture_audio=(winner_audio == 1), workers=workers, parts=parts,
    )
    audio_path = aud_a if winner_audio == 0 else aud_b
    rate = rate_a if winner_audio == 0 else rate_b
    assert audio_path is not None

    # Stage 2: composite in 60-frame-aligned chunks so -ss keyframe seek is exact!
    step = max(60, ((total_frames // parts) // 60) * 60)
    cuts = list(range(0, total_frames, step))
    if cuts[-1] != total_frames:
        cuts.append(total_frames)
    c_jobs = [
        (
            a.stem, b.stem, str(raw_a), str(raw_b), labels, title,
            k0, k1, str(work / f"race_{idx:03d}.mp4"),
        )
        for idx, (k0, k1) in enumerate(zip(cuts, cuts[1:]))
    ]
    print(f"[race] Stage 2/2: compositing {total_frames:,}f across {len(c_jobs)} chunks ({workers} workers)...", flush=True)
    done = 0
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        futs = [pool.submit(_compose_chunk, job) for job in c_jobs]
        for f in as_completed(futs):
            f.result()
            done += 1
            if done % 6 == 0 or done == len(c_jobs):
                print(f"  [stage2] chunk {done}/{len(c_jobs)} done", flush=True)

    (work / "race_videos.txt").write_text("".join(f"file '{job[8]}'\n" for job in c_jobs))
    out.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(work / "race_videos.txt"),
            "-f", "s16le", "-ar", str(int(rate)), "-ac", "2", "-i", str(audio_path),
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-af", "apad",
            "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out),
        ],
        capture_output=True, text=True, check=False,
    )
    if res.returncode:
        raise RuntimeError(f"ffmpeg final race join failed: {res.stderr.strip()}")
    shutil.rmtree(work, ignore_errors=True)
    return out


__all__ = ["RaceCompositor", "render_race_parallel"]
