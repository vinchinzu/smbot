"""Review renders of a traced tape: split sidebar, captions, clips, A/B.

Pixels come from replaying the tape's own buttons (from power-on, or from a
row-leave checkpoint for a clip); times and findings come from telemetry.
A render never writes RAM and is not a proof: ``audit_master_tape.py`` is.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterator, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from retro_harness.env import read_state_bytes
from retro_harness.video import FrameVideoWriter
from super_metroid.review.findings import FPS, Finding, Visit, find_all, room_visits
from super_metroid.review.report import clock, names, room_label, signed, split_table, target_segments
from super_metroid.review.telemetry import Telemetry, review_dir
from super_metroid.splice.benchmark import KPDR_REFERENCE_SPLITS, checkpoint_dir_for, format_rta

W, H = 1920, 1080
GAME_X, GAME_Y, SCALE = 24, 24, 4
SLOW = 30  # frames between redraws of everything but the run clock, segment clock, room timer and pad
SIDE_X, SIDE_W = 1072, 824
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


# ------------------------------------------------------------------- sidebar
# Right edge of each split column; the label is left-aligned at 18.
_COLUMNS = (("TIME", 322), ("SEG", 428), ("55 SEG", 528), ("SEG ±", 610), ("TOTAL ±", 708))
_BASE_X, _EDGE = 806, 806
_LIST_Y, _LINE = 188, 25  # every split stays on screen
_LAST_Y, _ROOM_Y, _PAD_Y = 770, 858, 948
_BAR_Y = GAME_Y + 224 * SCALE + 12
_BAR_W = 256 * SCALE
_BAR_H = H - 24 - _BAR_Y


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


class Sidebar:
    """Run and segment clocks, every split against 55:00, the last split, room, input and info bar."""

    def __init__(self, t: Telemetry, base: Telemetry | None, base_label: str, title: str) -> None:
        self.t, self.base, self.base_label, self.title = t, base, base_label, title
        self.ctrl = int(t.splits.get("ceres_control_frame", 0))
        self.splits = split_table(t, base)
        done = {s["id"] for s in self.splits}
        self.pending = [s for s in KPDR_REFERENCE_SPLITS if s.id not in done]
        self.entries: list[Any] = [*self.splits, *self.pending]
        self.targets = target_segments()
        self.total_target = float(sum(self.targets.values()))
        self.visits = room_visits(t)
        self.visit_starts = np.array([v.start for v in self.visits])
        self.base_visits: dict[tuple[int, int, int], Visit] = {v.key: v for v in room_visits(base)} if base else {}
        self.names = names()
        ship = t.splits.get("splits", {}).get("ship")
        self.ship = None if ship is None else int(ship["rta_frames"])
        base_ship = base.splits.get("splits", {}).get("ship") if base else None
        self.base_ship = None if base_ship is None else int(base_ship["rta_frames"])
        self.bar_total = float(self.ship) if self.ship else self.total_target
        self.bar_ticks = self._compute_bar_ticks()
        self.row_bounds = t.row_bounds()
        self.row_starts = np.array([s for s, _e, _r in self.row_bounds], dtype=np.int64)
        self.last_row_end = self.row_bounds[-1][1] if self.row_bounds else 0
        self.clean_badge = _load_clean_badge(t.stem)
        self._cache_key: tuple[int, int] | None = None
        self._cache: Image.Image | None = None
        self._chrome_key: tuple[Any, ...] | None = None
        self._chrome: np.ndarray | None = None
        self._tiles: dict[tuple[Any, ...], np.ndarray] = {}
        self._pads: dict[tuple[bool, ...], np.ndarray] = {}

    def _compute_bar_ticks(self) -> list[float]:
        ticks: list[float] = []
        cum = 0.0
        for s in self.entries:
            if isinstance(s, dict):
                cum = float(s["frames"])
            else:
                cum += self.targets[s.id]
            ticks.append(min(1.0, max(0.0, cum / max(1.0, self.bar_total))))
        return ticks

    def _locate_row(self, frame: int) -> tuple[dict[str, Any] | None, int]:
        if not self.row_bounds:
            return None, 0
        idx = int(np.searchsorted(self.row_starts, frame, side="right")) - 1
        idx = max(0, min(idx, len(self.row_bounds) - 1))
        start, _end, row = self.row_bounds[idx]
        return row, frame - start

    def _index(self, frame: int) -> tuple[int, int]:
        rta = frame - self.ctrl
        done = sum(1 for s in self.splits if s["frames"] <= rta)
        visit = int(np.searchsorted(self.visit_starts, frame, side="right")) - 1
        return done, visit

    def _static(self, done: int, visit: int) -> Image.Image:
        image = Image.new("RGB", (SIDE_W, H - 48), BG)
        d = ImageDraw.Draw(image)
        d.rounded_rectangle((0, 0, SIDE_W - 1, 150), 10, fill=PANEL)
        d.text((18, 10), self.title, fill=TEXT, font=font(24, True))
        sub = (
            f"Ceres control to Ship, 60 fps · ± vs 55:00 & {self.base_label}"
            if self.base
            else "Ceres control to Ship, 60 fps. ± against 55:00 pace"
        )
        d.text((18, 124), sub, fill=DIM, font=font(15))
        self._split_list(d, done)
        self._last_split(d, done)
        d.rounded_rectangle((0, _ROOM_Y, SIDE_W - 1, _PAD_Y - 8), 10, fill=PANEL)
        if 0 <= visit < len(self.visits):
            v = self.visits[visit]
            d.text((18, _ROOM_Y + 8), room_label(v.room, self.names), fill=TEXT, font=font(22, True))
            other = self.base_visits.get(v.key)
            if other:
                d.text((150, _ROOM_Y + 50), f"{self.base_label} {other.frames / FPS:.2f}s", fill=MUTED, font=font(17))
        previous = visit - 1
        if previous >= 0 and self.visits[previous].room:
            v = self.visits[previous]
            other = self.base_visits.get(v.key)
            d.text((470, _ROOM_Y + 50), "last room", fill=DIM, font=font(15))
            d.text((570, _ROOM_Y + 45), f"{v.frames / FPS:.2f}s", fill=TEXT, font=font(22))
            if other:
                self._delta(d, _EDGE, _ROOM_Y + 45, v.frames - other.frames, size=22)
        d.rounded_rectangle((0, _PAD_Y, SIDE_W - 1, H - 49), 10, fill=PANEL)
        return image

    def _split_list(self, d: Any, done: int) -> None:
        d.rounded_rectangle((0, 156, SIDE_W - 1, _LAST_Y - 6), 10, fill=PANEL)
        d.text((18, 165), "SPLIT", fill=MUTED, font=font(14, True))
        for label, x in (*_COLUMNS, *(((self.base_label, _BASE_X),) if self.base else ())):
            d.text((x, 165), label, fill=MUTED, font=font(14, True), anchor="ra")
        entries: list[tuple[str, Any]] = [("done", s) for s in self.splits[:done]]
        entries += [("next", s) for s in self.splits[done:]]
        entries += [("pending", s) for s in self.pending]
        for k, (state, s) in enumerate(entries):
            y = _LIST_Y + k * _LINE
            if k == done:
                d.rounded_rectangle((8, y - 2, SIDE_W - 9, y + _LINE - 3), 5, fill=NOW)
            split_id = s["id"] if isinstance(s, dict) else s.id
            label = s["label"] if isinstance(s, dict) else s.label
            if isinstance(s, dict) and s["shifted"]:
                label += " †"
            d.text((18, y), label, fill=TEXT if state == "done" or k == done else MUTED, font=font(18, k == done))
            target = self.targets[split_id]
            time_x, seg_x, target_x, delta_x, total_x = (x for _label, x in _COLUMNS)
            d.text((target_x, y), _short(target), fill=MUTED if state == "done" else DIM, font=font(18), anchor="ra")
            if state != "done":
                continue
            d.text((time_x, y), _short(s["frames"]), fill=TEXT, font=font(18), anchor="ra")
            faster = s["segment_frames"] < target
            d.text((seg_x, y), _short(s["segment_frames"]), fill=GOLD if faster else TEXT, font=font(18), anchor="ra")
            self._delta(d, delta_x, y, s["delta_target_segment"], size=18)
            self._delta(d, total_x, y, s["delta_target"], size=18)
            self._delta(d, _BASE_X, y, s["delta_base"], size=18)

    def _last_split(self, d: Any, done: int) -> None:
        d.rounded_rectangle((0, _LAST_Y, SIDE_W - 1, _ROOM_Y - 8), 10, fill=PANEL)
        d.text((18, _LAST_Y + 8), "LAST SPLIT", fill=MUTED, font=font(14, True))
        if not done:
            return
        s = self.splits[done - 1]
        d.text((18, _LAST_Y + 36), s["label"], fill=TEXT, font=font(24, True))
        for label, x in (("segment", 490), ("segment ±", 645), ("total ±", _EDGE)):
            d.text((x, _LAST_Y + 8), label, fill=DIM, font=font(15), anchor="ra")
        d.text((490, _LAST_Y + 32), _short(s["segment_frames"]), fill=TEXT, font=font(30, True), anchor="ra")
        self._delta(d, 645, _LAST_Y + 34, s["delta_target_segment"], size=28)
        self._delta(d, _EDGE, _LAST_Y + 34, s["delta_target"], size=28)

    @staticmethod
    def _delta(d: Any, x: int, y: int, frames: float | None, *, size: int = 19) -> None:
        if frames is None:
            return
        color = GOOD if frames < -0.5 else BAD if frames > 0.5 else MUTED
        seconds = frames / FPS
        text = f"{seconds:+.1f}" if abs(seconds) < 100 else f"{'+' if seconds > 0 else '-'}{int(abs(seconds)) // 60}:{int(abs(seconds)) % 60:02d}"
        d.text((x, y), text, fill=color, font=font(size), anchor="ra")

    def paint(self, canvas: Image.Image, frame: int) -> None:
        """The sidebar panel as it stands at ``frame``; its clocks and pad are stamped per frame."""
        key = self._index(frame)
        if key != self._cache_key or self._cache is None:
            self._cache_key, self._cache = key, self._static(*key)
        canvas.paste(self._cache, (SIDE_X, 24))
        ImageDraw.Draw(canvas).text((SIDE_X + 18, 24 + 66), "segment", fill=DIM, font=font(15))

    # ------------------------------------------------------------ per frame
    def chrome(self, frame: int, active: Sequence[dict[str, Any]], banner: str) -> np.ndarray:
        """Everything but the game, the clocks and the pad, redrawn every ``SLOW`` frames.

        Splits, loadout, row detail and captions need no frame accuracy, so
        they are drawn once and reused until a split, a room, a caption or the
        half second changes.
        """
        key = (frame // SLOW, *self._index(frame), tuple(c["start"] for c in active), banner)
        if key != self._chrome_key or self._chrome is None:
            canvas = Image.new("RGB", (W, H), BG)
            self.paint(canvas, frame)
            self.paint_bottom(canvas, frame, active, banner)
            self._chrome_key, self._chrome = key, np.array(canvas)
        return self._chrome

    def frame_image(self, obs: np.ndarray, frame: int, active: Sequence[dict[str, Any]], banner: str) -> np.ndarray:
        """One 1920x1080 RGB frame: cached chrome, the game, then the live clocks and pad."""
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
        done, visit = self._index(frame)
        rta = max(0, frame - self.ctrl)
        if self.ship is not None:
            rta = min(rta, self.ship)
        self._stamp(buf, SIDE_X + SIDE_W - 22, 24 + 48, format_rta(rta / FPS), font(62, True), GOOD, right=True)
        start = self.splits[done - 1]["frames"] if done else 0
        self._stamp(buf, SIDE_X + 18, 24 + 86, format_rta(max(0, rta - start) / FPS), font(28), TEXT)
        if 0 <= visit < len(self.visits):
            v = self.visits[visit]
            spent = frame - v.start
            other = self.base_visits.get(v.key)
            over = other is not None and spent > other.frames
            self._stamp(buf, SIDE_X + 18, 24 + _ROOM_Y + 42, f"{spent / FPS:.2f}s", font(26, True), BAD if over else TEXT)
        pad_key = tuple(bool(self.t.actions[frame][k]) for k in range(12))
        pad = self._pads.get(pad_key)
        if pad is None:
            img = Image.new("RGB", (776, 68), PANEL)
            _draw_buttons(ImageDraw.Draw(img), 0, 0, self.t.actions[frame])
            pad = self._pads[pad_key] = np.array(img)
        top = 24 + _PAD_Y + 8
        buf[top:top + pad.shape[0], SIDE_X + 18:SIDE_X + 18 + pad.shape[1]] = pad

    def paint_bottom(
        self,
        canvas: Image.Image,
        frame: int,
        active: Sequence[dict[str, Any]],
        banner: str,
    ) -> None:
        """Render the bottom info bar (live split progress, loadout, row detail) or captions."""
        d = ImageDraw.Draw(canvas)
        px, py, pw, ph = GAME_X, _BAR_Y, _BAR_W, _BAR_H
        d.rounded_rectangle((px, py, px + pw, py + ph), 10, fill=PANEL)

        done, _visit = self._index(frame)
        rta = max(0, frame - self.ctrl)
        if self.ship is not None:
            rta = min(rta, self.ship)
        row, offset = self._locate_row(frame)
        shown = clock(max(0, frame - self.t.video_start))[:-3]  # whole seconds: it is redrawn twice a second

        if active or banner:
            y = py + 10
            if banner:
                d.text((px + 18, y), banner, fill=MUTED, font=font(18, True))
                y += 26
            for caption in active[-2:]:
                d.rectangle((px + 8, y + 3, px + 13, y + 23), fill=KIND_COLOR.get(caption["kind"], TEXT))
                for line in _wrap(d, caption["text"], font(19), pw - 50, 1 if len(active) > 1 or banner else 2):
                    d.text((px + 24, y), line, fill=TEXT, font=font(19))
                    y += 24
            split_lbl = (
                (self.entries[done]["label"] if isinstance(self.entries[done], dict) else self.entries[done].label)
                if done < len(self.entries)
                else "Ship"
            )
            rtag = f"r{row['row']}+{offset}" if row else ""
            foot_l = f"{rtag}  ·  {split_lbl}"
            d.text((px + 18, py + ph - 26), foot_l, fill=MUTED, font=font(15))
            d.text((px + pw - 18, py + ph - 26), f"vid {shown}", fill=DIM, font=font(15), anchor="ra")
            return

        py += 14  # two rows and a bar fill the panel; centre them
        # --- Row 1: active split badge, live segment vs target, cumulative deltas ---
        total_n = len(self.entries)
        complete = done >= total_n and self.ship is not None
        pill_fill = (26, 74, 52) if complete else NOW
        pill_fg = GOOD if complete else TEXT
        pill_text = f"{total_n}/{total_n}" if complete else f"{min(done + 1, total_n)}/{total_n}"
        d.rounded_rectangle((px + 14, py + 8, px + 80, py + 32), 6, fill=pill_fill)
        d.text((px + 47, py + 20), pill_text, fill=pill_fg, font=font(14, True), anchor="mm")

        if not complete and done < total_n:
            cur = self.entries[done]
            cur_id = cur["id"] if isinstance(cur, dict) else cur.id
            cur_lbl = cur["label"] if isinstance(cur, dict) else cur.label
            seg_tgt = self.targets[cur_id]
            seg_start = self.splits[done - 1]["frames"] if done else 0
            seg_elapsed = max(0, rta - seg_start)
            d.text((px + 92, py + 9), cur_lbl, fill=TEXT, font=font(19, True))
            d.text((px + 324, py + 13), "SEG", fill=DIM, font=font(13, True))
            seg_text = _short(seg_elapsed)
            seg_face = font(18, True)
            d.text((px + 358, py + 9), seg_text, fill=BAD if seg_elapsed > seg_tgt else TEXT, font=seg_face)
            after_seg = px + 362 + int(d.textlength(seg_text, font=seg_face))
            d.text((after_seg, py + 11), f"/ {_short(seg_tgt)}", fill=MUTED, font=font(16))
        else:
            d.text((px + 92, py + 9), "Ship — Credits", fill=GOOD, font=font(19, True))
            d.text((px + 324, py + 13), "FINAL", fill=DIM, font=font(13, True))
            d.text((px + 374, py + 9), format_rta((self.ship or rta) / FPS), fill=GOLD, font=font(18, True))

        rx = px + pw - 14
        if done > 0:
            last = self.splits[done - 1]
            if self.base and last["delta_base"] is not None:
                db = last["delta_base"]
                b_txt = f"vs {self.base_label} {_fmt_delta(db)}"
                b_col = GOOD if db < -0.5 else BAD if db > 0.5 else MUTED
                b_face = font(17, True)
                d.text((rx, py + 10), b_txt, fill=b_col, font=b_face, anchor="ra")
                rx -= int(d.textlength(b_txt, font=b_face)) + 20
            dt = last["delta_target"]
            t_txt = f"55:00 {_fmt_delta(dt)}"
            t_col = GOOD if dt < -0.5 else BAD if dt > 0.5 else MUTED
            d.text((rx, py + 10), t_txt, fill=t_col, font=font(17, True), anchor="ra")
        elif self.base_ship is not None:
            d.text((rx, py + 11), f"{self.base_label} {format_rta(self.base_ship / FPS)}", fill=MUTED, font=font(16), anchor="ra")
        else:
            d.text((rx, py + 11), "target 55:00.00", fill=DIM, font=font(16), anchor="ra")

        # --- Progress bar with 23 split ticks ---
        bx, by, bw, bh = px + 14, py + 39, pw - 28, 8
        d.rounded_rectangle((bx, by, bx + bw, by + bh), 3, fill=(28, 35, 52))
        frac = min(1.0, max(0.0, rta / max(1.0, self.bar_total)))
        fw = int(round(bw * frac))
        if fw >= 4:
            ahead = done > 0 and (
                self.splits[done - 1]["delta_target"] <= 0
                or (self.splits[done - 1]["delta_base"] is not None and self.splits[done - 1]["delta_base"] < 0)
            )
            d.rounded_rectangle((bx, by, bx + fw, by + bh), 3, fill=GOOD if (ahead or complete) else (96, 175, 245))
        for tf in self.bar_ticks[:-1]:
            tx = bx + int(round(bw * tf))
            d.line((tx, by, tx, by + bh - 1), fill=BG if tx < bx + fw else (56, 66, 90), width=1)

        # --- Row 2: current ledger row/skill detail + coordinates + clean badge + clock ---
        d.line((px + 14, py + 66, px + pw - 14, py + 66), fill=(30, 36, 52), width=1)
        ry3 = py + 76
        rx3 = px + pw - 14
        vid_txt = f"vid {shown}"
        vid_face = font(15)
        d.text((rx3, ry3), vid_txt, fill=DIM, font=vid_face, anchor="ra")
        rx3 -= int(d.textlength(vid_txt, font=vid_face)) + 16

        pos_txt = f"({int(self.t.x[frame])},{int(self.t.y[frame])}) 0x{int(self.t.room[frame]):04X}"
        pos_face = font(15)
        d.text((rx3, ry3), pos_txt, fill=MUTED, font=pos_face, anchor="ra")
        rx3 -= int(d.textlength(pos_txt, font=pos_face)) + 16

        if self.clean_badge:
            c_face = font(14, True)
            d.text((rx3, ry3 + 1), self.clean_badge, fill=GOOD, font=c_face, anchor="ra")
            rx3 -= int(d.textlength(self.clean_badge, font=c_face)) + 16

        left_limit = max(120, rx3 - (px + 14))
        if self.last_row_end and frame >= self.last_row_end:
            d.text((px + 14, ry3), "CREDITS", fill=GOOD, font=font(15, True))
            d.text((px + 94, ry3), "Full Clean completion — credits roll", fill=TEXT, font=font(15))
        elif row is not None:
            rtag = f"r{row['row']}+{offset}"
            rtag_face = font(15, True)
            d.text((px + 14, ry3), rtag, fill=MUTED, font=rtag_face)
            tag_w = int(d.textlength(rtag, font=rtag_face)) + 12
            desc = str(row.get("name") or row.get("policy_rule_id") or row.get("method") or "")
            if desc and left_limit > tag_w + 40:
                desc_face = font(15)
                d.text((px + 14 + tag_w, ry3), _truncate(d, desc, desc_face, left_limit - tag_w), fill=TEXT, font=desc_face)


def _short(frames: float) -> str:
    text = format_rta(frames / FPS)
    return text[1:] if text.startswith("0") and len(text) > 7 else text


def _draw_buttons(d: Any, x: int, y: int, action: Sequence[int]) -> None:
    """A compact SNES pad: lit pills in controller order."""
    layout = (
        ("L", 10, 0, 0), ("UP", 4, 110, 0), ("LEFT", 6, 30, 38), ("DOWN", 5, 110, 38), ("RIGHT", 7, 190, 38),
        ("SEL", 2, 300, 38), ("STA", 3, 376, 38), ("Y", 1, 490, 38), ("X", 9, 570, 0), ("B", 0, 570, 38),
        ("A", 8, 650, 38), ("R", 11, 720, 0),
    )
    for label, index, dx, dy in layout:
        lit = bool(action[index])
        box = (x + dx, y + dy, x + dx + (70 if len(label) > 2 else 56), y + dy + 30)
        d.rounded_rectangle(box, 7, fill=(103, 232, 164) if lit else (40, 48, 66))
        d.text(((box[0] + box[2]) // 2, (box[1] + box[3]) // 2), label, fill=BG if lit else MUTED, font=font(15, True), anchor="mm")


def _compose(sidebar: Sidebar, obs: np.ndarray, frame: int, captions: Sequence[dict[str, Any]], banner: str) -> np.ndarray:
    active = [c for c in captions if c["start"] <= frame < c["end"]]
    return sidebar.frame_image(obs, frame, active, banner)


def _writer(out: Path, rate: float) -> FrameVideoWriter:
    return FrameVideoWriter(out, width=W, height=H, fps=60, scale=1, crf=19, preset="veryfast", audio_rate=rate)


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
            "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out),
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
    with _writer(out, rate) as writer:
        for k in range(max(lengths) + 120):
            canvas = Image.new("RGB", (W, H), BG)
            d = ImageDraw.Draw(canvas)
            for side, (t, span, leg) in enumerate(zip((a, b), (span_a, span_b), legs)):
                x = 128 if side == 0 else 1024
                j = min(k, len(leg) - 1)
                canvas.paste(Image.fromarray(leg[j][0]).resize((768, 672), Image.NEAREST), (x, 200))
                finished = k >= len(leg)
                d.text((x, 60), labels[side], fill=TEXT, font=font(40, True))
                d.text((x + 768, 56), f"{min(k, len(leg)) / FPS:6.2f}s", fill=GOOD if finished else TEXT, font=font(48, True), anchor="ra")
                d.text((x, 130), room_label(int(t.room[span[0] + j]), table), fill=MUTED, font=font(24))
                _draw_buttons(d, x, 900, t.actions[span[0] + j])
            if k >= min(lengths):
                diff = lengths[1] - lengths[0]
                d.text((W // 2, 1020), f"{labels[1]} {signed(diff)}", fill=GOOD if diff < 0 else BAD, font=font(40, True), anchor="mm")
            # The audio follows the second (new) leg and goes quiet with it.
            audio = legs[1][k][1] if k < lengths[1] else np.zeros_like(legs[1][-1][1])
            writer.write(np.asarray(canvas), audio=audio)
    return out


__all__ = [
    "Replayer", "contact_sheet", "highlight_reel", "load_captions", "notes_to_commentary",
    "parse_clock", "render", "render_parallel", "review_dir", "row_span", "side_by_side",
]
