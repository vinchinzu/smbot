"""Review renders of a traced tape: split sidebar, captions, clips, A/B.

Pixels come from replaying the tape's own buttons (from power-on, or from a
row-leave checkpoint for a clip); times and findings come from telemetry.
A render never writes RAM and is not a proof: ``audit_master_tape.py`` is.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any, Iterator, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from retro_harness.env import read_state_bytes
from retro_harness.video import FrameVideoWriter
from super_metroid.paths import GAME_DIR
from super_metroid.review.findings import FPS, Finding, find_all
from super_metroid.review.report import clock, names, room_label, signed, split_table
from super_metroid.review.telemetry import Telemetry, review_dir
from super_metroid.splice.benchmark import KPDR_REFERENCE_SPLITS, checkpoint_dir_for, format_rta

SCALE = 4
GAME_X, GAME_Y = 0, 0
SIDE_X, SIDE_W = 256 * SCALE, 256  # the game at 4x, then the info strip
W, H = SIDE_X + SIDE_W, 224 * SCALE  # 1280 x 896
CRF = 22
BG = (9, 11, 17)
PANEL = (19, 23, 34)
TEXT = (232, 238, 250)
MUTED = (128, 142, 166)
DIM = (82, 94, 116)
GOOD = (96, 220, 140)
BAD = (240, 108, 108)
GOLD = (245, 200, 80)
NOW = (36, 52, 84)
KIND_COLOR = {
    "pause": GOLD, "dither": GOLD, "fallback": BAD, "damage": BAD,
    "bombjump": (180, 140, 250), "note": (110, 190, 250), "fix": GOOD,
}
_FONT_FILES = (
    "/usr/share/fonts/TTF/JetBrainsMonoNerdFont-{}.ttf",
    "/usr/share/fonts/liberation/LiberationMono-{}.ttf",
)
_FONTS: dict[tuple[int, bool], Any] = {}


def font(size: int, bold: bool = False) -> Any:
    key = (size, bold)
    if key not in _FONTS:
        style = "Bold" if bold else "Regular"
        for pattern in _FONT_FILES:
            path = Path(pattern.format(style))
            if path.is_file():
                _FONTS[key] = ImageFont.truetype(str(path), size)
                break
        else:
            _FONTS[key] = ImageFont.load_default(size=size)
    return _FONTS[key]


def parse_clock(text: str) -> int:
    """``m:ss.cc`` / ``h:mm:ss`` of a video -> frames after its start (Ceres entry)."""
    seconds = 0.0
    for part in text.strip().split(":"):
        seconds = seconds * 60 + float(part)
    return int(round(seconds * FPS))


def row_span(t: Telemetry, first: int, last: int) -> tuple[int, int]:
    picked = [(s, e) for s, e, row in t.row_bounds() if first <= int(row["row"]) <= last]
    if not picked:
        raise KeyError(f"rows {first}-{last} are not in the traced tape")
    return picked[0][0], picked[-1][1]


class Replayer:
    """One emulator that yields ``(index, rgb, audio)`` for any frame span."""

    def __init__(self, *, backend: str | None = None) -> None:
        self.backend = backend
        self._power_on()

    def _power_on(self) -> None:
        from super_metroid.dev.common import make_dev_env

        self.env = make_dev_env(backend=self.backend)
        self.env.reset()
        self.fresh = True

    def frames(self, t: Telemetry, start: int, end: int) -> Iterator[tuple[int, np.ndarray, np.ndarray]]:
        position = self._seek(t, start)
        checked = False
        self.fresh = False
        for i in range(position, end):
            obs = self.env.step(t.actions[i])[0]
            if i < start:
                continue
            if not checked or i % 600 == 0:
                ram = self.env.get_ram()
                room = int(ram[0x79B]) | int(ram[0x79C]) << 8
                x = int(ram[0xAF6]) | int(ram[0xAF7]) << 8
                if room != int(t.room[i]) or x != int(t.x[i]):
                    raise RuntimeError(f"replay desynced at frame {i}: room 0x{room:04X} x={x}")
                checked = True
            yield i, obs, self.env.em.get_audio()

    def _seek(self, t: Telemetry, start: int) -> int:
        """Restore the nearest row-leave checkpoint at or before ``start``."""
        from super_metroid.dev.common import tape_backend

        report = json.loads(Path(t.stem).with_suffix(".json").read_text())
        backend = self.backend or tape_backend(report)
        if getattr(self.env, "backend", "snes9x") != backend:
            self.backend = backend
            self.env.close()
            self._power_on()
        directory = checkpoint_dir_for(report["tape_sha256"], backend=backend)
        for first, end, row in reversed(t.row_bounds()):
            if end <= start:
                path = directory / f"row{int(row['row']):03d}_leave.state"
                if path.is_file():
                    self.env.em.set_state(read_state_bytes(path))
                    return end
        if not self.fresh:
            # Neither a second reset nor a restored boot snapshot replays like
            # a cold boot (it desyncs minutes later), so start a new core.
            self.env.close()
            self._power_on()
        return 0

    def close(self) -> None:
        self.env.close()

    def audio_rate(self, fps: float | None = 60) -> float:
        # When fps is None, preserve the core's native sample rate (zero 60↔60.1 Hz rescaling).
        if fps is None:
            return float(self.env.em.get_audio_rate())
        return self.env.em.get_audio_rate() * fps / self.env.em.get_screen_rate()


def contact_sheet(t: Telemetry, start: int, end: int, out: Path, *, every: int = 0, columns: int = 6) -> Path:
    """Evenly spaced frames labelled with offset, position and buttons."""
    from retro_harness.video import format_snes_buttons

    every = every or max(1, (end - start) // 48)
    cells = []
    rep = Replayer()
    try:
        for i, obs, _audio in rep.frames(t, start, end):
            if (i - start) % every:
                continue
            cell = Image.new("RGB", (256, 252), BG)
            cell.paste(Image.fromarray(obs), (0, 0))
            draw = ImageDraw.Draw(cell)
            row, off = t.locate(i)
            draw.text((2, 224), f"{clock(max(0, i - t.video_start))} r{row['row']}+{off} E{int(t.energy[i])}", fill=TEXT, font=font(11))
            draw.text((2, 237), f"({int(t.x[i])},{int(t.y[i])}) {format_snes_buttons(t.actions[i])}", fill=MUTED, font=font(11))
            cells.append(cell)
    finally:
        rep.close()
    rows = (len(cells) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * 260, max(1, rows) * 256), (60, 60, 70))
    for k, cell in enumerate(cells):
        sheet.paste(cell, ((k % columns) * 260 + 2, (k // columns) * 256 + 2))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return out


# ------------------------------------------------------------------ captions
def load_captions(t: Telemetry, path: Path | None, *, auto: bool = False) -> list[dict[str, Any]]:
    """Commentary entries as absolute frame windows on this tape."""
    out: list[dict[str, Any]] = []
    if path is not None:
        for entry in json.loads(path.read_text()):
            try:
                start = t.row_start(int(entry["row"])) + int(entry.get("offset", 0))
            except KeyError:
                continue
            out.append({
                "start": start,
                "end": start + int(entry.get("frames", 240)),
                "text": str(entry["text"]),
                "kind": str(entry.get("kind", "note")),
            })
    if auto:
        out.extend(caption_for(f) for f in find_all(t) if _worth_saying(f))
    return sorted(out, key=lambda c: c["start"])


def _worth_saying(f: Finding) -> bool:
    if {"fanfare", "elevator", "drain"} & set(f.tags):
        return False
    return f.cost >= 36 if f.kind != "bombjump" else True


def caption_for(f: Finding) -> dict[str, Any]:
    return {
        "start": f.start,
        "end": max(f.end, f.start + 120),
        "text": f"{f.kind.upper()}  {f.detail}  (r{f.row}+{f.offset})",
        "kind": f.kind,
    }


def notes_to_commentary(t: Telemetry, text: str) -> list[dict[str, Any]]:
    """``12:34 the wall jump misses`` lines -> row-anchored commentary entries."""
    out = []
    for line in text.splitlines():
        match = re.match(r"\s*[-*]?\s*(\d+(?::\d+){1,2}(?:\.\d+)?)\s+(.*\S)", line)
        if not match:
            continue
        index = min(t.video_start + parse_clock(match.group(1)), len(t) - 1)
        row, offset = t.locate(index)
        out.append({
            "row": int(row["row"]),
            "offset": offset,
            "frames": 240,
            "text": match.group(2),
            "kind": "note",
            "video_time": match.group(1),
            "room": f"0x{int(t.room[index]):04X}",
        })
    return out


def _wrap(draw: Any, text: str, face: Any, width: int, limit: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=face) > width and line:
            lines.append(line)
            line = word
        else:
            line = trial
    lines.append(line)
    return lines[:limit]


# --------------------------------------------------------------------- strip
# The game fills the frame at 4x. One 256 px strip on its right holds the
# info, 20% of the frame (owner, 2026-12-16: at most a quarter). Pace is
# measured against the PRKD world record room by room
# (docs/routes/PRKD_WR_ROOMS.csv). The pad is replaced by a scrolling input roll.
WR_CSV = GAME_DIR / "docs" / "routes" / "PRKD_WR_ROOMS.csv"
WR_ORIGIN = 275  # WR video frame of Ceres control, where its row 1 starts
_PAD = 8
_INNER = SIDE_W - 2 * _PAD
_CLOCK_Y, _PACE_Y = 0, 50
_ROOM_Y = 86
_SPLIT_Y, _SPLIT_LINE, _SPLIT_ROWS = 170, 21, 8
_TIME_X, _DELTA_X = 190, SIDE_W - _PAD
_ROLL_HEAD_Y = 364
_ROLL_Y = 386
_CELL, _LANE_W = 3, 20
_FUTURE, _PAST = 16, 120
_NOTE_Y = _ROLL_Y + (_FUTURE + 1 + _PAST) * _CELL + 8
# Lanes: d-pad, face buttons in Super Famicom colours, shoulders, select/start.
_DPAD, _SHOULDER, _MENU = (205, 214, 232), (186, 152, 250), (150, 160, 182)
_LANES = (
    ("←", 6, _DPAD), ("→", 7, _DPAD), ("↑", 4, _DPAD), ("↓", 5, _DPAD),
    ("Y", 1, (88, 204, 112)), ("B", 0, (240, 204, 64)), ("X", 9, (92, 156, 255)), ("A", 8, (236, 84, 84)),
    ("L", 10, _SHOULDER), ("R", 11, _SHOULDER), ("s", 2, _MENU), ("S", 3, _MENU),
)
_LANE_IDX = np.array([index for _glyph, index, _rgb in _LANES])
_LANE_RGB = np.array([rgb for _glyph, _index, rgb in _LANES], dtype=np.float32)
_UNLIT = np.array((30, 36, 52), dtype=np.float32)


def _fmt_delta(frames: float) -> str:
    seconds = frames / FPS
    if abs(seconds) < 100:
        return f"{seconds:+.1f}s"
    sign = "+" if seconds > 0 else "-"
    total = int(abs(seconds))
    return f"{sign}{total // 60}:{total % 60:02d}"


def _truncate(d: Any, text: str, face: Any, max_width: int) -> str:
    if d.textlength(text, font=face) <= max_width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if d.textlength(text[:mid] + "…", font=face) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…" if lo > 0 else "…"


def _load_clean_badge(stem: str) -> str:
    path = Path(stem).with_suffix(".json")
    if not path.is_file():
        return ""
    try:
        report = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return ""
    proof = report.get("proof") or {}
    if (
        proof.get("success")
        and proof.get("rom_vanilla")
        and proof.get("state_loads", 1) == 0
        and proof.get("ram_writes", 1) == 0
        and proof.get("deaths", 1) == 0
    ):
        return "CLEAN 0L/0W/0D"
    return ""


def wr_rows(path: Path | None = None) -> dict[int, tuple[str, int, int]]:
    """Row -> (from room, WR start, WR end), in frames since the WR's Ceres control."""
    path = path or WR_CSV
    if not path.is_file():
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        return {
            int(r["row"]): (r["from_room"].lower(), int(r["wr_start"]) - WR_ORIGIN, int(r["wr_end"]) - WR_ORIGIN)
            for r in csv.DictReader(handle)
        }


def input_roll(
    actions: np.ndarray, frame: int, *, future: int = _FUTURE, past: int = _PAST,
    cell: int = _CELL, lane_w: int = _LANE_W,
) -> np.ndarray:
    """One lane per button, scrolling down: the next presses above the now line, held ones below it."""
    idx = np.arange(frame + future, frame - past - 1, -1)
    ok = (idx >= 0) & (idx < len(actions))
    lit = np.zeros((len(idx), len(_LANES)), dtype=bool)
    lit[ok] = np.asarray(actions)[idx[ok]][:, _LANE_IDX] != 0
    shade = np.where(idx > frame, 0.35, np.where(idx == frame, 1.0, 0.75)).astype(np.float32)
    rgb = np.where(lit[:, :, None], _LANE_RGB[None] * shade[:, None, None], _UNLIT)
    img = np.repeat(np.repeat(rgb.astype(np.uint8), cell, axis=0), lane_w, axis=1)
    img[:, lane_w - 2::lane_w] = PANEL
    img[:, lane_w - 1::lane_w] = PANEL
    now = future * cell
    img[now - 1] = img[now + cell] = (235, 240, 250)
    return img


def _pace(frames: float | None) -> str:
    """Signed seconds, one decimal; minutes past 100 s."""
    return "" if frames is None else _fmt_delta(frames)


def _mmss(frames: float) -> str:
    total = int(frames // FPS)
    hours, rest = divmod(total, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


class Sidebar:
    """The info strip: run clock, pace against the WR, room time, splits and the input roll."""

    def __init__(self, t: Telemetry, base: Telemetry | None, base_label: str, title: str) -> None:
        self.t, self.base, self.base_label, self.title = t, base, base_label, title
        self.ctrl = int(t.splits.get("ceres_control_frame", 0))
        self.splits = split_table(t, base)
        done = {s["id"] for s in self.splits}
        self.pending = [s for s in KPDR_REFERENCE_SPLITS if s.id not in done]
        # The run clock stops at boarding (the human timer), not at the ledger's
        # ship split, which adds the launch cutscene (640f on PRKD v12).
        ship = t.splits.get("splits", {}).get("ship")
        board = t.boarding
        self.ship = board - self.ctrl if board is not None else None if ship is None else int(ship["rta_frames"])
        self.row_bounds = t.row_bounds()
        self.row_starts = np.array([s for s, _e, _r in self.row_bounds], dtype=np.int64)
        self.last_row_end = self.row_bounds[-1][1] if self.row_bounds else 0
        # WR frames for every traced row that follows the WR's route.
        table = wr_rows()
        self.wr: dict[int, tuple[int, int]] = {}
        for _s, _e, row in self.row_bounds:
            ref = table.get(int(row["row"]))
            if ref and str(row.get("room", "")).lower() == ref[0]:
                self.wr[int(row["row"])] = ref[1:]
        row_end = {int(row["row"]): e - self.ctrl for _s, e, row in self.row_bounds}
        for s in self.splits:  # a split is compared where its room is left
            r = s.get("row")
            ref = self.wr.get(r) if r is not None else None
            s["wr_frames"] = None if ref is None else ref[1]
            s["delta_wr"] = None if ref is None or r not in row_end else row_end[r] - ref[1]
        self.base_start: dict[int, int] = {}
        if base is not None:
            base_ctrl = int(base.splits.get("ceres_control_frame", 0))
            self.base_start = {int(row["row"]): s - base_ctrl for s, _e, row in base.row_bounds()}
        self.names = names()
        self.clean_badge = _load_clean_badge(t.stem)
        self._chrome_key: tuple[Any, ...] | None = None
        self._chrome: np.ndarray | None = None
        self._tiles: dict[tuple[Any, ...], np.ndarray] = {}

    def _row_at(self, frame: int) -> int:
        return max(0, int(np.searchsorted(self.row_starts, frame, side="right")) - 1)

    def _index(self, frame: int) -> tuple[int, int]:
        rta = frame - self.ctrl
        done = sum(1 for s in self.splits if s["frames"] <= rta)
        return done, self._row_at(frame) if self.row_bounds else -1

    def _row_info(self, k: int) -> tuple[int, int, dict[str, Any]] | None:
        return self.row_bounds[k] if 0 <= k < len(self.row_bounds) else None

    def _static(self, done: int, k: int, active: Sequence[dict[str, Any]], banner: str) -> Image.Image:
        image = Image.new("RGB", (SIDE_W, H), PANEL)
        d = ImageDraw.Draw(image)
        info = self._row_info(k)
        row = info[2] if info else None
        number = int(row["row"]) if row else 0
        # Pace at this room's entry: against the WR, and the base tape if given.
        wr_right = _PAD
        if info and number in self.wr:
            ahead = (info[0] - self.ctrl) - self.wr[number][0]
            wr_right = self._delta(d, _PAD, _PACE_Y, ahead, size=19, prefix="WR ", left=True)
        if info and number in self.base_start:
            ahead = (info[0] - self.ctrl) - self.base_start[number]
            # Right-aligned against the left-aligned WR pace: shrink, then drop the label, so they never touch.
            fits = [(size, f"{self.base_label} ") for size in (16, 14, 12)] + [(12, "")]
            for size, prefix in fits:
                text = prefix + _pace(ahead)
                left = d.textbbox((_DELTA_X, _PACE_Y + 2), text, font=font(size, True), anchor="ra")[0]
                if left >= wr_right + 8:
                    break
            self._delta(d, _DELTA_X, _PACE_Y + 2, ahead, size=size, prefix=prefix)
        d.line((_PAD, _ROOM_Y - 8, SIDE_W - _PAD, _ROOM_Y - 8), fill=NOW)
        # The room, the WR's time in it, and how the last room went.
        if row is not None:
            label = "Ceres intro" if number == 0 else str(row.get("name") or room_label(int(str(row["room"]), 16), self.names))
            d.text((_PAD, _ROOM_Y), _truncate(d, label, font(15, True), _INNER), fill=TEXT, font=font(15, True))
        if number in self.wr:
            wr_f = self.wr[number][1] - self.wr[number][0]
            d.text((_DELTA_X, _ROOM_Y + 28), f"WR {wr_f / FPS:.2f}", fill=MUTED, font=font(15), anchor="ra")
        last = self._row_info(k - 1)
        if last and int(last[2]["row"]) > 0:
            spent = last[1] - last[0]
            d.text((_PAD, _ROOM_Y + 56), f"last {spent / FPS:.2f}", fill=DIM, font=font(14))
            ref = self.wr.get(int(last[2]["row"]))
            if ref:
                self._delta(d, _DELTA_X, _ROOM_Y + 56, spent - (ref[1] - ref[0]), size=14)
        self._split_list(d, done)
        # Roll lane names.
        d.line((_PAD, _ROLL_HEAD_Y - 4, SIDE_W - _PAD, _ROLL_HEAD_Y - 4), fill=NOW)
        for n, (glyph, _index, rgb) in enumerate(_LANES):
            cx = _PAD + n * _LANE_W + (_LANE_W - 2) // 2
            d.text((cx, _ROLL_HEAD_Y), glyph, fill=rgb, font=font(15, True), anchor="ma")
        # Captions, then the Clean badge.
        y = _NOTE_Y
        if banner:
            d.text((_PAD, y), _truncate(d, banner, font(13, True), _INNER), fill=GOLD, font=font(13, True))
            y += 18
        for caption in active[-2:]:
            d.rectangle((_PAD, y + 3, _PAD + 3, y + 15), fill=KIND_COLOR.get(caption["kind"], TEXT))
            for line in _wrap(d, caption["text"], font(13), _INNER - 8, 2):
                d.text((_PAD + 8, y), line, fill=TEXT, font=font(13))
                y += 17
        if self.clean_badge:
            d.text((_PAD, H - 20), self.clean_badge, fill=GOOD, font=font(12, True))
        return image

    def _split_list(self, d: Any, done: int) -> None:
        d.line((_PAD, _SPLIT_Y - 6, SIDE_W - _PAD, _SPLIT_Y - 6), fill=NOW)
        d.text((_PAD, _SPLIT_Y), "SPLIT", fill=MUTED, font=font(12, True))
        d.text((_TIME_X, _SPLIT_Y), "TIME", fill=MUTED, font=font(12, True), anchor="ra")
        d.text((_DELTA_X, _SPLIT_Y), "WR ±", fill=MUTED, font=font(12, True), anchor="ra")
        first = max(0, min(done - (_SPLIT_ROWS - 3), len(self.splits) - _SPLIT_ROWS))
        for n, s in enumerate(self.splits[first:first + _SPLIT_ROWS]):
            k = first + n
            y = _SPLIT_Y + 18 + n * _SPLIT_LINE
            if k == done:
                d.rectangle((_PAD - 4, y - 1, SIDE_W - _PAD + 4, y + _SPLIT_LINE - 3), fill=NOW)
            face = font(14, k == done)
            d.text((_PAD, y), _truncate(d, s["label"], face, _TIME_X - 64 - _PAD), fill=TEXT if k <= done else DIM, font=face)
            if k < done:
                d.text((_TIME_X, y), _mmss(s["frames"]), fill=TEXT, font=font(14), anchor="ra")
                self._delta(d, _DELTA_X, y, s["delta_wr"], size=14)
            elif s["wr_frames"] is not None:  # still ahead: the WR's time leaving that room
                d.text((_TIME_X, y), _mmss(s["wr_frames"]), fill=DIM, font=font(14), anchor="ra")

    @staticmethod
    def _delta(d: Any, x: int, y: int, frames: float | None, *, size: int = 19, prefix: str = "", left: bool = False) -> int:
        """Draw a pace delta; return the text's right edge (``x`` when nothing is drawn)."""
        if frames is None:
            return x
        color = GOOD if frames < -0.5 else BAD if frames > 0.5 else MUTED
        text, anchor = prefix + _pace(frames), "la" if left else "ra"
        d.text((x, y), text, fill=color, font=font(size, True), anchor=anchor)
        return int(d.textbbox((x, y), text, font=font(size, True), anchor=anchor)[2])

    # ------------------------------------------------------------ per frame
    def chrome(self, frame: int, active: Sequence[dict[str, Any]], banner: str) -> np.ndarray:
        """The frame without the game, the clocks and the roll: redrawn at a split, a room or a caption."""
        key = (*self._index(frame), tuple(c["start"] for c in active), banner)
        if key != self._chrome_key or self._chrome is None:
            canvas = Image.new("RGB", (W, H), BG)
            canvas.paste(self._static(*self._index(frame), active, banner), (SIDE_X, 0))
            self._chrome_key, self._chrome = key, np.array(canvas)
        return self._chrome

    def frame_image(self, obs: np.ndarray, frame: int, active: Sequence[dict[str, Any]], banner: str) -> np.ndarray:
        """One W x H frame: cached chrome, the game, then the live clocks and roll."""
        buf = self.chrome(frame, active, banner).copy()
        if obs.shape[:2] == (224, 256):
            game = np.repeat(np.repeat(obs, SCALE, axis=0), SCALE, axis=1)
        else:
            game = np.asarray(Image.fromarray(obs).resize((256 * SCALE, 224 * SCALE), Image.NEAREST))
        buf[GAME_Y:GAME_Y + 224 * SCALE, GAME_X:GAME_X + 256 * SCALE] = game
        self._stamp_live(buf, frame)
        return buf

    def _stamp(self, buf: np.ndarray, x: int, y: int, text: str, face: Any, fill: tuple[int, int, int], *, right: bool = False) -> None:
        """Monospace text from cached glyph tiles on the panel colour."""
        first = None
        for k, ch in enumerate(text):
            key = (ch, id(face), fill)
            tile = self._tiles.get(key)
            if tile is None:
                ascent, descent = face.getmetrics()
                img = Image.new("RGB", (int(round(face.getlength("0"))), ascent + descent), PANEL)
                ImageDraw.Draw(img).text((0, 0), ch, fill=fill, font=face)
                tile = self._tiles[key] = np.array(img)
            if first is None:
                first = x - tile.shape[1] * len(text) if right else x
            h, w = tile.shape[:2]
            buf[y:y + h, first + k * w:first + (k + 1) * w] = tile

    def _stamp_live(self, buf: np.ndarray, frame: int) -> None:
        rta = max(0, frame - self.ctrl)
        finished = self.ship is not None and rta >= self.ship
        if self.ship is not None:
            rta = min(rta, self.ship)
        clock_text = format_rta(rta / FPS)
        clock_text = clock_text[1:] if clock_text.startswith("0") and len(clock_text) > 5 else clock_text
        self._stamp(buf, SIDE_X + SIDE_W - _PAD, _CLOCK_Y, clock_text, font(40, True), GOLD if finished else GOOD, right=True)
        info = self._row_info(self._row_at(frame)) if self.row_bounds else None
        if info and int(info[2]["row"]) > 0 and not (self.last_row_end and frame >= self.last_row_end):
            spent = frame - info[0]
            ref = self.wr.get(int(info[2]["row"]))
            over = ref is not None and spent > ref[1] - ref[0]
            self._stamp(buf, SIDE_X + _PAD, _ROOM_Y + 22, f"{spent / FPS:5.2f}", font(24, True), BAD if over else TEXT)
        roll = input_roll(self.t.actions, frame)
        buf[_ROLL_Y:_ROLL_Y + roll.shape[0], SIDE_X + _PAD:SIDE_X + _PAD + roll.shape[1]] = roll



def _compose(sidebar: Sidebar, obs: np.ndarray, frame: int, captions: Sequence[dict[str, Any]], banner: str) -> np.ndarray:
    active = [c for c in captions if c["start"] <= frame < c["end"]]
    return sidebar.frame_image(obs, frame, active, banner)


def _writer(out: Path, rate: float) -> FrameVideoWriter:
    return FrameVideoWriter(out, width=W, height=H, fps=60, scale=1, crf=CRF, preset="veryfast", audio_rate=rate, audio_bitrate="128k")


def render(
    t: Telemetry,
    spans: Sequence[tuple[int, int]],
    out: Path,
    *,
    base: Telemetry | None = None,
    base_label: str = "base",
    title: str = "Super Metroid any% Clean",
    captions: Sequence[dict[str, Any]] = (),
    banners: Sequence[str] = (),
) -> Path:
    """Render ``spans`` of the tape back to back with the sidebar."""
    sidebar = Sidebar(t, base, base_label, title)
    rep = Replayer()
    try:
        with _writer(out, rep.audio_rate()) as writer:
            for k, (start, end) in enumerate(spans):
                banner = banners[k] if k < len(banners) else ""
                live = [c for c in captions if c["end"] > start and c["start"] < end]
                for i, obs, audio in rep.frames(t, start, end):
                    writer.write(_compose(sidebar, obs, i, live, banner), audio=audio)
    finally:
        rep.close()
    return out


def _chunk_spans(t: Telemetry, start: int, end: int, parts: int) -> list[tuple[int, int]]:
    """Cut ``[start, end)`` near even sizes, only at row-leave checkpoints.

    A chunk that begins on a checkpoint restores bit-exact and replays no frame
    it does not render.
    """
    report = json.loads(Path(t.stem).with_suffix(".json").read_text())
    directory = checkpoint_dir_for(report["tape_sha256"])
    ends = [
        e for _s, e, row in t.row_bounds()
        if start < e < end and (directory / f"row{int(row['row']):03d}_leave.state").is_file()
    ]
    cuts = [start]
    for k in range(1, parts):
        want = start + (end - start) * k // parts
        pick = min(ends, key=lambda e: abs(e - want), default=None)
        if pick is not None and pick > cuts[-1]:
            cuts.append(pick)
    cuts.append(end)
    return list(zip(cuts, cuts[1:]))


def _render_chunk(job: tuple[Any, ...]) -> tuple[int, float]:
    """One worker: a silent video file plus the raw audio of one frame span."""
    from super_metroid.review import telemetry

    stem, base_stem, base_label, title, captions, (start, end), video_path, audio_path = job
    t = telemetry.load(Path(stem))
    base = telemetry.load(Path(base_stem)) if base_stem else None
    sidebar = Sidebar(t, base, base_label, title)
    live = [c for c in captions if c["end"] > start and c["start"] < end]
    rep = Replayer()
    try:
        rate = rep.audio_rate()
        with _writer(Path(video_path), None) as writer, open(audio_path, "wb") as pcm:
            for i, obs, audio in rep.frames(t, start, end):
                writer.write(_compose(sidebar, obs, i, live, ""))
                np.ascontiguousarray(audio, dtype=np.int16).tofile(pcm)
    finally:
        rep.close()
    return start, rate


def render_parallel(
    t: Telemetry,
    start: int,
    end: int,
    out: Path,
    *,
    base: Telemetry | None = None,
    base_label: str = "base",
    title: str = "Super Metroid any% Clean",
    captions: Sequence[dict[str, Any]] = (),
    workers: int = 12,
    parts: int = 36,
) -> Path:
    """:func:`render` of one span across processes: same frames, same 60 fps.

    The span is cut at row-leave checkpoints (so ``review trace`` must have run),
    each piece is rendered by its own emulator, and the pieces are joined with
    the video copied and the audio encoded once.
    """
    import multiprocessing
    import shutil
    import subprocess
    from concurrent.futures import ProcessPoolExecutor, as_completed

    spans = _chunk_spans(t, start, end, parts)
    out = out.resolve()  # the concat list is read relative to its own folder
    work = out.parent / f".{out.stem}.parts"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    jobs = [
        (t.stem, base.stem if base else None, base_label, title, list(captions), span,
         str(work / f"{k:03d}.mp4"), str(work / f"{k:03d}.s16le"))
        for k, span in enumerate(spans)
    ]
    rate = 0.0
    done = 0
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        futures = [pool.submit(_render_chunk, job) for job in jobs]
        for future in as_completed(futures):
            rate = future.result()[1]
            done += 1
            print(f"  chunk {done}/{len(jobs)} done", flush=True)
    (work / "videos.txt").write_text("".join(f"file '{job[6]}'\n" for job in jobs))
    with open(work / "audio.s16le", "wb") as joined:
        for job in jobs:
            with open(job[7], "rb") as pcm:
                shutil.copyfileobj(pcm, joined)
    out.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(work / "videos.txt"),
            "-f", "s16le", "-ar", str(int(rate)), "-ac", "2", "-i", str(work / "audio.s16le"),
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-af", "apad",
            "-b:a", "128k", "-shortest", "-movflags", "+faststart", str(out),
        ],
        capture_output=True, text=True, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"ffmpeg join failed: {result.stderr.strip()}")
    shutil.rmtree(work, ignore_errors=True)
    return out


def highlight_reel(
    t: Telemetry,
    out: Path,
    *,
    base: Telemetry | None = None,
    base_label: str = "base",
    top: int = 12,
    kinds: Sequence[str] | None = None,
    max_row: int | None = None,
    pad: float = 2.0,
) -> Path:
    """The worst ``top`` moments, in run order, with a caption per clip."""
    picked = [
        f for f in find_all(t)
        if not {"fanfare", "elevator", "drain", "boss"} & set(f.tags)
        and (not kinds or f.kind in kinds)
        and (max_row is None or f.row <= max_row)
    ]
    picked = sorted(sorted(picked, key=lambda f: -f.cost)[:top], key=lambda f: f.start)
    if not picked:
        raise ValueError("no findings match")
    margin = int(pad * FPS)
    table = names()
    spans = [(max(0, f.start - margin), min(len(t), f.end + margin)) for f in picked]
    banners = [
        f"clip {k}/{len(picked)}   {room_label(f.room, table)}   row {f.row}+{f.offset}   "
        f"video {clock(max(0, f.start - t.video_start))}"
        for k, f in enumerate(picked, start=1)
    ]
    return render(
        t, spans, out, base=base, base_label=base_label, title="Review reel",
        captions=[caption_for(f) for f in picked], banners=banners,
    )


def side_by_side(
    a: Telemetry,
    span_a: tuple[int, int],
    b: Telemetry,
    span_b: tuple[int, int],
    out: Path,
    *,
    labels: Sequence[str] = ("before", "after"),
) -> Path:
    """Both tapes start a leg together; the one that finishes first holds."""
    # One emulator per process, so capture each leg before composing.
    legs = []
    for t, (start, end) in ((a, span_a), (b, span_b)):
        rep = Replayer()
        try:
            legs.append([(obs.copy(), audio.copy()) for _i, obs, audio in rep.frames(t, start, end)])
            rate = rep.audio_rate()
        finally:
            rep.close()
    lengths = [len(leg) for leg in legs]
    table = names()
    # Two 3x games side by side, each with its input roll on its outer edge.
    cw, ch, top, lane = 1664, 800, 92, 9
    with FrameVideoWriter(out, width=cw, height=ch, fps=60, scale=1, crf=CRF, preset="veryfast",
                          audio_rate=rate, audio_bitrate="128k") as writer:
        for k in range(max(lengths) + 120):
            canvas = Image.new("RGB", (cw, ch), BG)
            d = ImageDraw.Draw(canvas)
            rolls = []
            for side, (t, span, leg) in enumerate(zip((a, b), (span_a, span_b), legs)):
                x = 120 if side == 0 else 776
                j = min(k, len(leg) - 1)
                canvas.paste(Image.fromarray(leg[j][0]).resize((768, 672), Image.NEAREST), (x, top))
                finished = k >= len(leg)
                d.text((x, 14), labels[side], fill=TEXT, font=font(30, True))
                d.text((x + 768, 10), f"{min(k, len(leg)) / FPS:6.2f}s", fill=GOOD if finished else TEXT, font=font(36, True), anchor="ra")
                d.text((x, 56), room_label(int(t.room[span[0] + j]), table), fill=MUTED, font=font(18))
                rx = 8 if side == 0 else cw - 8 - len(_LANES) * lane
                for n, (glyph, _index, rgb) in enumerate(_LANES):
                    d.text((rx + n * lane + 3, top - 18), glyph, fill=rgb, font=font(11, True), anchor="ma")
                rolls.append((rx, input_roll(t.actions, span[0] + j, future=16, past=207, lane_w=lane)))
            if k >= min(lengths):
                diff = lengths[1] - lengths[0]
                d.text((cw // 2, ch - 30), f"{labels[1]} {signed(diff)}", fill=GOOD if diff < 0 else BAD, font=font(32, True), anchor="mm")
            frame = np.array(canvas)
            for rx, roll in rolls:
                frame[top:top + roll.shape[0], rx:rx + roll.shape[1]] = roll
            # The audio follows the second (new) leg and goes quiet with it.
            audio = legs[1][k][1] if k < lengths[1] else np.zeros_like(legs[1][-1][1])
            writer.write(frame, audio=audio)
    return out


__all__ = [
    "Replayer", "contact_sheet", "highlight_reel", "input_roll", "load_captions", "notes_to_commentary",
    "parse_clock", "render", "render_parallel", "review_dir", "row_span", "side_by_side", "wr_rows",
]
