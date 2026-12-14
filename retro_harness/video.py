"""High-level emulator video capture shared across games.

One recorder surface for continuous / showcase MP4s:

- nearest-neighbor scale, x264 quality knobs (``crf`` / ``preset`` / ``fps``)
- optional stereo s16le audio mux from ``env.em.get_audio()``
- optional bottom footer with frame clock + pressed buttons
- ``layout="youtube"``: 1920x1080 pad + left stream stack (timer, pad, cam)
- optional start gate (skip until frame N, or until a room id latches)

Game packages should only supply presets (paths, room ids, default cutoffs),
not their own ffmpeg pipes.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from typing import Any, BinaryIO, Protocol, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from retro_harness.controls import pressed_nes_buttons, pressed_snes_buttons
from retro_harness.video_layout import (
    YOUTUBE_HEIGHT,
    YOUTUBE_WIDTH,
    compose_youtube_frame,
    youtube_gameplay_scale,
)

FOOTER_HEIGHT = 16


FpsLike = int | float | Fraction | str


def parse_fps(fps: FpsLike) -> tuple[float, str]:
    """Normalize integer, float, ``Fraction``, or ``'num/den'`` FPS to ``(float_fps, ffmpeg_str)``."""
    if isinstance(fps, Fraction):
        val = float(fps)
        spec = f"{fps.numerator}/{fps.denominator}" if fps.denominator != 1 else str(fps.numerator)
    elif isinstance(fps, str):
        text = fps.strip()
        if "/" in text:
            frac = Fraction(text)
            val = float(frac)
            spec = f"{frac.numerator}/{frac.denominator}"
        else:
            val = float(text)
            spec = text
    else:
        val = float(fps)
        spec = str(fps)
    if val <= 0:
        raise ValueError("fps must be positive")
    return val, spec


@dataclass(frozen=True)
class VideoCaptureConfig:
    """Capture settings (encode quality, audio, footer, start gate).

    Start gate is game-agnostic:

    - ``start_room_id``: write nothing until ``room_id`` matches, then latch
    - ``start_frame``: write nothing until ``frame >= start_frame``
    - both unset: write immediately

    When both are set, room latch wins (frame gate is ignored after room opens).
    """

    fps: FpsLike = 60
    scale: int = 2
    crf: int = 17
    preset: str = "medium"
    audio: bool = True
    audio_bitrate: str = "192k"
    footer: bool = True
    start_frame: int | None = None
    start_room_id: int | None = None
    # ``native`` = source * scale (+ optional footer). ``youtube`` = 16:9
    # canvas with a left stream stack (YouTube 60 fps ladder).
    layout: str = "native"
    canvas_width: int | None = None
    canvas_height: int | None = None
    buttons: str = "snes"

    def __post_init__(self) -> None:
        parse_fps(self.fps)
        if self.scale < 0:
            raise ValueError("scale must be >= 0 (0 = auto-fit youtube canvas)")
        if self.layout == "native" and self.scale < 1:
            raise ValueError("native layout requires scale >= 1")
        if self.layout not in ("native", "youtube"):
            raise ValueError(f"unknown video layout: {self.layout!r}")
        if self.buttons not in ("snes", "nes"):
            raise ValueError(f"unknown buttons layout: {self.buttons!r}")
        if not 0 <= self.crf <= 51:
            raise ValueError("crf must be in 0..51")
        if self.start_frame is not None and self.start_frame < 0:
            raise ValueError("start_frame must be >= 0")

    @classmethod
    def high_quality(cls, **overrides: Any) -> VideoCaptureConfig:
        """Slower encode + lower CRF + 3× nearest-neighbor upscale."""
        base: dict[str, Any] = dict(
            fps=60,
            scale=3,
            crf=15,
            preset="slow",
            audio=True,
            footer=True,
        )
        base.update(overrides)
        return cls(**base)

    @classmethod
    def youtube(cls, **overrides: Any) -> VideoCaptureConfig:
        """1080p60 padded capture so YouTube keeps 60 fps.

        Gameplay is integer NN-scaled into a square playfield on a
        1920x1080 canvas; timer, controller, and cam sit in the left
        stack. ``scale=0`` auto-fits the square. No 16 px footer and
        no intro card — those are opt-in on the native layout.
        """
        base: dict[str, Any] = dict(
            fps=60,
            scale=0,
            crf=17,
            preset="veryfast",
            audio=True,
            footer=False,
            layout="youtube",
            canvas_width=YOUTUBE_WIDTH,
            canvas_height=YOUTUBE_HEIGHT,
        )
        base.update(overrides)
        return cls(**base)

    def to_dict(self) -> dict[str, object]:
        fps_val, _ = parse_fps(self.fps)
        return {
            "fps": int(fps_val) if fps_val.is_integer() else round(fps_val, 6),
            "scale": self.scale,
            "crf": self.crf,
            "preset": self.preset,
            "audio": self.audio,
            "audio_bitrate": self.audio_bitrate,
            "footer": self.footer,
            "start_frame": self.start_frame,
            "start_room_id": self.start_room_id,
            "layout": self.layout,
            "canvas_width": self.canvas_width,
            "canvas_height": self.canvas_height,
            "buttons": self.buttons,
        }


def should_capture_frame(
    *,
    frame: int,
    room_id: int | None,
    config: VideoCaptureConfig,
    recording_started: bool,
) -> tuple[bool, bool]:
    """Return ``(write_this_frame, recording_started_after)``.

    ``recording_started`` latches once the gate opens so room-based starts
    keep capturing after leaving the trigger room.
    """
    if recording_started:
        return True, True

    if config.start_room_id is not None:
        if room_id is not None and room_id == config.start_room_id:
            return True, True
        return False, False

    if config.start_frame is not None:
        if frame >= config.start_frame:
            return True, True
        return False, False

    return True, True


def format_snes_buttons(action: np.ndarray | Sequence[int] | None) -> str:
    """Compact pressed-button label (e.g. ``A+B+RIGHT``)."""
    if action is None:
        return "---"
    names = pressed_snes_buttons([int(v) for v in action])
    if not names:
        return "---"
    order = (
        "UP",
        "DOWN",
        "LEFT",
        "RIGHT",
        "A",
        "B",
        "X",
        "Y",
        "L",
        "R",
        "START",
        "SELECT",
    )
    ordered = [name for name in order if name in names]
    return "+".join(ordered) if ordered else "---"


def short_clock(frame: int, fps: float) -> str:
    """Return ``MM:SS`` for a live footer clock."""
    seconds = int(frame / fps) if fps > 0 else 0
    minutes, secs = divmod(seconds, 60)
    return f"{minutes:02d}:{secs:02d}"


def render_button_footer(
    obs: np.ndarray,
    *,
    action: np.ndarray | Sequence[int] | None,
    frame: int,
    fps: int,
    footer_bg: tuple[int, int, int] = (5, 10, 18),
    clock_color: tuple[int, int, int] = (103, 232, 164),
    frame_color: tuple[int, int, int] = (150, 170, 190),
    button_color: tuple[int, int, int] = (255, 214, 102),
) -> np.ndarray:
    """Extend one RGB frame with a bottom bar: frame · clock · buttons."""
    rgb = np.asarray(obs, dtype=np.uint8)
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError(f"expected HxWx3 RGB frame, got {rgb.shape}")
    height, width = rgb.shape[:2]
    canvas = np.zeros((height + FOOTER_HEIGHT, width, 3), dtype=np.uint8)
    canvas[:height] = rgb
    canvas[height:] = footer_bg
    image = Image.fromarray(canvas)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=8)

    left = f"F{frame:06d}"
    clock = short_clock(frame, float(fps))
    buttons = format_snes_buttons(action)

    draw.text((4, height + 4), left, fill=frame_color, font=font)
    left_w = draw.textbbox((0, 0), left, font=font)[2]
    draw.text((4 + left_w + 8, height + 4), clock, fill=clock_color, font=font)
    button_w = draw.textbbox((0, 0), buttons, font=font)[2]
    draw.text(
        (width - button_w - 4, height + 4),
        buttons,
        fill=button_color,
        font=font,
    )
    return np.asarray(image)


def concat_videos(
    parts: Sequence[str | Path],
    output: str | Path,
    *,
    reencode: bool = False,
    crf: int = 17,
    preset: str = "medium",
) -> dict[str, object]:
    """Concatenate H.264 clips with ffmpeg (stream-copy by default)."""
    paths = [Path(p).resolve() for p in parts]
    if not paths:
        raise ValueError("concat_videos requires at least one part")
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"missing video part: {path}")
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".txt",
        delete=False,
        encoding="utf-8",
    ) as list_file:
        for path in paths:
            escaped = str(path).replace("'", r"'\''")
            list_file.write(f"file '{escaped}'\n")
        list_path = Path(list_file.name)

    try:
        command = [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_path),
        ]
        if reencode:
            command.extend(
                [
                    "-an",
                    "-c:v",
                    "libx264",
                    "-preset",
                    preset,
                    "-crf",
                    str(crf),
                    "-pix_fmt",
                    "yuv420p",
                ]
            )
        else:
            command.extend(["-c", "copy"])
        command.append(str(out))
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            stderr = (result.stderr or "").strip()
            raise RuntimeError(
                f"ffmpeg concat failed ({result.returncode}): {stderr or 'no stderr'}"
            )
    finally:
        list_path.unlink(missing_ok=True)

    return {
        "path": str(out),
        "parts": [str(p) for p in paths],
        "reencode": reencode,
        "bytes": out.stat().st_size if out.is_file() else 0,
    }


class FrameVideoWriter:
    """Low-level ffmpeg RGB pipe with optional audio mux and button footer."""

    def __init__(
        self,
        path: str | Path,
        *,
        width: int,
        height: int,
        fps: FpsLike = 60,
        scale: int = 2,
        crf: int = 17,
        preset: str = "medium",
        audio_rate: int | float | None = None,
        audio_bitrate: str = "192k",
        footer: bool = False,
        layout: str = "native",
        canvas_width: int | None = None,
        canvas_height: int | None = None,
        buttons: str = "snes",
    ) -> None:
        if width <= 0 or height <= 0:
            raise ValueError("frame dimensions must be positive")
        fps_float, fps_ffmpeg = parse_fps(fps)
        if scale < 0:
            raise ValueError("scale must be >= 0")
        if layout not in ("native", "youtube"):
            raise ValueError(f"unknown video layout: {layout!r}")
        if layout == "native" and scale < 1:
            raise ValueError("native layout requires scale >= 1")
        if audio_rate is not None and audio_rate <= 0:
            raise ValueError("audio_rate must be positive")

        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise RuntimeError("ffmpeg is required to record video")

        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.width = width
        self.height = height
        self.fps = fps_float
        self.fps_spec = fps_ffmpeg
        self.scale = scale
        self.crf = crf
        self.preset = preset
        self.footer = footer and layout == "native"
        self.layout = layout
        self.buttons = buttons
        self.canvas_width = canvas_width or YOUTUBE_WIDTH
        self.canvas_height = canvas_height or YOUTUBE_HEIGHT
        self.audio_rate = int(audio_rate) if audio_rate is not None else None
        self.audio_bitrate = audio_bitrate
        self.audio_bytes_written = 0
        self.frames = 0
        self.frames_written = 0  # alias used by showcase / golf callers
        if layout == "youtube":
            self.scale = scale or youtube_gameplay_scale(
                width, height, self.canvas_width, self.canvas_height
            )
            self._pipe_width = self.canvas_width
            self._pipe_height = self.canvas_height
            self._vf_scale = 1
        else:
            self._pipe_width = width
            self._pipe_height = height + FOOTER_HEIGHT if self.footer else height
            self._vf_scale = scale
        self._src_height = self._pipe_height
        self._video_path = self.path
        self._audio_handle = None
        self._audio_path: Path | None = None

        if self.audio_rate is not None:
            video_temp = tempfile.NamedTemporaryFile(
                dir=self.path.parent,
                prefix=f".{self.path.stem}.",
                suffix=f".video{self.path.suffix}",
                delete=False,
            )
            video_temp.close()
            self._video_path = Path(video_temp.name)
            audio_temp = tempfile.NamedTemporaryFile(
                dir=self.path.parent,
                prefix=f".{self.path.stem}.",
                suffix=".s16le",
                delete=False,
            )
            self._audio_handle = audio_temp
            self._audio_path = Path(audio_temp.name)

        command = [
            ffmpeg,
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pixel_format",
            "rgb24",
            "-video_size",
            f"{self._pipe_width}x{self._pipe_height}",
            "-framerate",
            self.fps_spec,
            "-i",
            "-",
            "-vf",
            (
                f"scale=iw*{self._vf_scale}:ih*{self._vf_scale}:flags=neighbor,"
                "pad=ceil(iw/2)*2:ceil(ih/2)*2"
            ),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(self._video_path),
        ]
        # stderr is a file. A pipe deadlocks once a long encode fills it.
        log = tempfile.NamedTemporaryFile(
            dir=self.path.parent,
            prefix=f".{self.path.stem}.",
            suffix=".ffmpeg.log",
            delete=False,
        )
        self._stderr_handle = log
        self._stderr_path = Path(log.name)
        self._process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=log,
        )
        if self._process.stdin is None:
            raise RuntimeError("ffmpeg did not expose stdin")
        self._stdin: BinaryIO = self._process.stdin
        self._finalized = False

    def write(
        self,
        frame: np.ndarray,
        *,
        audio: Any = None,
        action: np.ndarray | Sequence[int] | None = None,
        frame_index: int | None = None,
    ) -> None:
        """Append one HxWx3 RGB frame (optional stereo s16le audio + footer)."""
        rgb = np.asarray(frame, dtype=np.uint8)
        if rgb.ndim != 3 or rgb.shape[2] != 3:
            raise ValueError(f"expected HxWx3 RGB frame, got {rgb.shape}")
        if rgb.shape[0] != self.height or rgb.shape[1] != self.width:
            raise ValueError(
                f"frame size {rgb.shape[1]}x{rgb.shape[0]} != "
                f"{self.width}x{self.height}"
            )
        idx = self.frames if frame_index is None else frame_index
        if self.layout == "youtube":
            rgb = compose_youtube_frame(
                rgb,
                action=action,
                frame=idx,
                fps=self.fps,
                buttons=self.buttons,
                canvas_width=self.canvas_width,
                canvas_height=self.canvas_height,
                scale=self.scale,
            )
        elif self.footer:
            rgb = render_button_footer(
                rgb,
                action=action,
                frame=idx,
                fps=self.fps,
            )
        if audio is not None:
            if self._audio_handle is None:
                raise RuntimeError("audio supplied without an audio_rate")
            audio_bytes = np.ascontiguousarray(audio, dtype=np.int16).tobytes()
            self._audio_handle.write(audio_bytes)
            self.audio_bytes_written += len(audio_bytes)
        self._stdin.write(np.ascontiguousarray(rgb, dtype=np.uint8).tobytes())
        self.frames += 1
        self.frames_written = self.frames

    def close(self) -> Path:
        """Finalize the MP4 (mux audio if present) and return the path."""
        if self._finalized:
            return self.path
        self._finalized = True
        if not self._stdin.closed:
            self._stdin.close()
        result = self._process.wait()
        detail = self._read_ffmpeg_log()
        if result:
            self._cleanup_temporary_files()
            raise RuntimeError(
                f"ffmpeg exited with status {result}"
                + (f": {detail}" if detail else "")
            )

        if self._audio_handle is not None:
            self._audio_handle.close()
            self._audio_handle = None
            try:
                if self.audio_bytes_written:
                    self._mux_audio()
                else:
                    shutil.move(str(self._video_path), str(self.path))
            finally:
                self._cleanup_temporary_files()
        return self.path

    def abort(self) -> None:
        """Close a failed capture without publishing the output MP4.

        Temporary encode/audio files are deleted. Direct-to-path encodes
        (no audio) are unlinked; a pre-existing output is left alone when
        audio mux has not yet written ``self.path``.
        """
        if self._finalized:
            return
        self._finalized = True
        wrote_direct = self._video_path == self.path
        try:
            if not self._stdin.closed:
                self._stdin.close()
        except Exception:
            pass
        if self._process.poll() is None:
            self._process.kill()
            try:
                self._process.wait(timeout=8)
            except Exception:
                pass
        self._read_ffmpeg_log()
        if self._audio_handle is not None:
            try:
                self._audio_handle.close()
            except Exception:
                pass
            self._audio_handle = None
        self._cleanup_temporary_files()
        if wrote_direct:
            self.path.unlink(missing_ok=True)

    def _mux_audio(self) -> None:
        assert self.audio_rate is not None
        assert self._audio_path is not None
        result = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(self._video_path),
                "-f",
                "s16le",
                "-ar",
                str(self.audio_rate),
                "-ac",
                "2",
                "-i",
                str(self._audio_path),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-af",
                "apad",
                "-b:a",
                self.audio_bitrate,
                "-shortest",
                "-movflags",
                "+faststart",
                str(self.path),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=False,
        )
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                f"ffmpeg failed ({result.returncode}) muxing {self.path}: {detail}"
            )

    def _read_ffmpeg_log(self) -> str:
        handle = getattr(self, "_stderr_handle", None)
        if handle is not None and not handle.closed:
            handle.close()
        path = getattr(self, "_stderr_path", None)
        if path is None or not path.is_file():
            return ""
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        path.unlink(missing_ok=True)
        return text

    def _cleanup_temporary_files(self) -> None:
        for path in (self._video_path, self._audio_path):
            if path is not None and path != self.path:
                path.unlink(missing_ok=True)

    def __enter__(self) -> FrameVideoWriter:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if exc_type is not None:
            self.abort()
            return
        self.close()


class VideoRecorder:
    """High-level continuous/showcase recorder used by game runtimes.

    Wraps :class:`FrameVideoWriter` with a start gate and ``env.em`` audio pull.
    Prefer this over constructing a bare writer in game code.
    """

    def __init__(
        self,
        path: str | Path,
        *,
        width: int,
        height: int,
        config: VideoCaptureConfig | None = None,
        audio_rate: int | float | None = None,
        segment_frames: int | None = None,
    ) -> None:
        self.config = config or VideoCaptureConfig()
        self._recording_started = (
            self.config.start_room_id is None and self.config.start_frame is None
        )
        resolved_rate = audio_rate if self.config.audio else None
        if self.config.audio and resolved_rate is None:
            # Caller may fill audio per-frame without a pre-known rate only if
            # they pass audio_rate explicitly; require it when audio is on.
            raise ValueError("audio_rate is required when config.audio is True")
        if segment_frames is not None and segment_frames < 1:
            raise ValueError("segment_frames must be >= 1")
        self._base_path = Path(path)
        self._audio_rate = resolved_rate if self.config.audio else None
        self.segment_frames = segment_frames
        self.parts: list[Path] = []
        self._part_index = 0
        self._closed_frames = 0
        self._finalized = False
        self._writer_kwargs = dict(
            width=width, height=height, fps=self.config.fps, scale=self.config.scale,
            crf=self.config.crf, preset=self.config.preset, audio_rate=self._audio_rate,
            audio_bitrate=self.config.audio_bitrate, footer=self.config.footer,
            layout=self.config.layout, canvas_width=self.config.canvas_width,
            canvas_height=self.config.canvas_height, buttons=self.config.buttons,
        )
        self._open_part()

    def _open_part(self) -> None:
        self._part_index += 1
        path = self._base_path
        if self.segment_frames is not None:
            path = path.with_name(f"{path.stem}_part{self._part_index:03d}{path.suffix}")
        self._writer = FrameVideoWriter(path, **self._writer_kwargs)

    def _rotate_part(self) -> None:
        self._closed_frames += self._writer.frames
        self.parts.append(self._writer.close())
        self._open_part()

    @property
    def path(self) -> Path:
        return self._writer.path

    @property
    def frames(self) -> int:
        if self._finalized:
            return self._closed_frames
        return self._closed_frames + self._writer.frames

    @property
    def frames_written(self) -> int:
        return self.frames

    @property
    def audio_bytes_written(self) -> int:
        return self._writer.audio_bytes_written

    def write(
        self,
        frame: np.ndarray,
        *,
        action: np.ndarray | Sequence[int] | None = None,
        audio: Any = None,
        frame_index: int | None = None,
        room_id: int | None = None,
    ) -> bool:
        """Write one frame if the start gate is open. Returns whether written."""
        idx = self.frames if frame_index is None else frame_index
        write, self._recording_started = should_capture_frame(
            frame=idx,
            room_id=room_id,
            config=self.config,
            recording_started=self._recording_started,
        )
        if not write:
            return False
        if self.segment_frames is not None and self._writer.frames >= self.segment_frames:
            self._rotate_part()
            if frame_index is None:
                idx = self.frames
        self._writer.write(
            frame,
            audio=audio,
            action=action,
            frame_index=idx,
        )
        return True

    def write_from_env(
        self,
        env: object,
        frame: np.ndarray,
        *,
        action: np.ndarray | Sequence[int] | None = None,
        frame_index: int | None = None,
        room_id: int | None = None,
    ) -> bool:
        """Write one frame, pulling stereo audio from ``env.em`` when enabled."""
        audio = None
        if self.config.audio:
            em = getattr(env, "em", None)
            if em is not None and hasattr(em, "get_audio"):
                audio = em.get_audio()
        return self.write(
            frame,
            action=action,
            audio=audio,
            frame_index=frame_index,
            room_id=room_id,
        )

    def close(self) -> Path:
        if self._finalized:
            return self.parts[-1] if self.parts else self._base_path
        self._finalized = True
        if self._writer.frames or not self.parts:
            self._closed_frames += self._writer.frames
            self.parts.append(self._writer.close())
        else:
            self._writer.abort()
        return self.parts[-1] if self.parts else self._base_path

    def abort(self) -> None:
        """Drop the open part. Parts already rotated stay on disk."""
        if self._finalized:
            return
        self._finalized = True
        self._writer.abort()

    def __enter__(self) -> VideoRecorder:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if exc_type is not None:
            self.abort()
            return
        self.close()


def probe_video_evidence(path: Path, expected_frames: int) -> dict[str, object]:
    """ffprobe a finished MP4 and compare frame count (video + optional audio)."""
    import hashlib
    import json

    command = [
        "ffprobe",
        "-v",
        "error",
        "-count_frames",
        "-show_entries",
        "stream=index,codec_type,codec_name,width,height,r_frame_rate,"
        "nb_read_frames,duration,sample_rate,channels",
        "-of",
        "json",
        str(path),
    ]
    payload = json.loads(subprocess.check_output(command, text=True))
    streams = payload.get("streams") or []
    video_stream = next(s for s in streams if s.get("codec_type") == "video")
    audio_stream = next(
        (s for s in streams if s.get("codec_type") == "audio"),
        None,
    )
    actual_frames = int(video_stream["nb_read_frames"])
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    evidence: dict[str, object] = {
        "path": str(path.resolve()),
        "sha256": digest.hexdigest(),
        "codec": video_stream["codec_name"],
        "width": int(video_stream["width"]),
        "height": int(video_stream["height"]),
        "frame_rate": video_stream["r_frame_rate"],
        "duration_seconds": float(video_stream.get("duration") or 0.0),
        "frames": actual_frames,
        "expected_frames": expected_frames,
        "frame_count_matches": actual_frames == expected_frames,
        "has_audio": audio_stream is not None,
    }
    if audio_stream is not None:
        evidence["audio"] = {
            "codec": audio_stream.get("codec_name"),
            "sample_rate": int(audio_stream.get("sample_rate") or 0),
            "channels": int(audio_stream.get("channels") or 0),
        }
    return evidence


# -- Multi-player / NES showcase footer (from retro_harness.recording_footer) ----

SNES_PLAYER_STRIDE = 12
NES_PLAYER_STRIDE = 9


def frame_timestamp(frame: int, fps: float) -> str:
    """Return ``F#####  MM:SS.cc`` (centiseconds) for recording overlays."""
    total_cs = int(round(frame * 100 / fps)) if fps > 0 else 0
    minutes, rem = divmod(total_cs, 60 * 100)
    secs, cs = divmod(rem, 100)
    return f"F{frame:05d}  {minutes:02d}:{secs:02d}.{cs:02d}"


def format_player_buttons(
    action: list[int] | None,
    *,
    players: int = 1,
    stride: int = SNES_PLAYER_STRIDE,
    layout: str = "snes",
) -> str:
    """Render pressed buttons for one or more players.

    ``layout`` is ``"snes"`` (default) or ``"nes"`` (9-button fceumm).
    """
    if action is None:
        return "P1:---"
    if layout == "nes":
        stride = NES_PLAYER_STRIDE
        press_fn = pressed_nes_buttons
    else:
        press_fn = pressed_snes_buttons
    parts: list[str] = []
    for player in range(players):
        start = player * stride
        end = start + stride
        if end > len(action) and start >= len(action):
            break
        chunk = action[start:end]
        names = press_fn(chunk)
        label = "+".join(sorted(names)) if names else "---"
        parts.append(f"P{player + 1}:{label}")
    return "  ".join(parts) if parts else "P1:---"


def render_footer_frame(
    obs: np.ndarray,
    *,
    upper_left: str,
    upper_right: str,
    lower_left: str,
    action: list[int] | None = None,
    players: int = 1,
    layout: str = "snes",
    footer_bg: tuple[int, int, int] = (5, 10, 18),
    upper_left_color: tuple[int, int, int] = (219, 234, 246),
    upper_right_color: tuple[int, int, int] = (103, 232, 164),
    lower_left_color: tuple[int, int, int] = (150, 170, 190),
    button_color: tuple[int, int, int] = (255, 214, 102),
) -> np.ndarray:
    """Extend the frame with a multi-line footer and live button labels."""
    rgb = np.asarray(obs, dtype=np.uint8)
    height, width = rgb.shape[:2]
    canvas = np.zeros((height + FOOTER_HEIGHT, width, 3), dtype=np.uint8)
    canvas[:height] = rgb
    canvas[height:] = footer_bg
    image = Image.fromarray(canvas, mode="RGB")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=8)

    draw.text((4, height), upper_left, fill=upper_left_color, font=font)
    clock_width = draw.textbbox((0, 0), upper_right, font=font)[2]
    draw.text(
        (width - clock_width - 4, height),
        upper_right,
        fill=upper_right_color,
        font=font,
    )

    draw.text((4, height + 8), lower_left, fill=lower_left_color, font=font)
    buttons = format_player_buttons(action, players=players, layout=layout)
    button_width = draw.textbbox((0, 0), buttons, font=font)[2]
    draw.text(
        (width - button_width - 4, height + 8),
        buttons,
        fill=button_color,
        font=font,
    )
    return np.asarray(image)


class FrameSink(Protocol):
    """Accept decorated RGB frames during a replay."""

    def write(self, frame: np.ndarray) -> None: ...


@dataclass(frozen=True)
class FooterLabels:
    """Three text fields rendered on the live recording banner."""

    upper_left: str
    upper_right: str
    lower_left: str


FooterProvider = Callable[[object, list[int], int, float], FooterLabels]


class CaptureSession:
    """Showcase / continuous capture session with footer decoration.

    Wraps env stepping with optional frame stride and a live button footer.
    Distinct from :class:`retro_harness.recorder.RecordingSession`, which is
    for labeled human save-state recording.
    """

    def __init__(
        self,
        env: object,
        *,
        sink: FrameSink,
        footer: FooterProvider,
        fps: float,
        frame_stride: int = 1,
        players: int = 1,
        idle_action: Callable[[], list[int]] | None = None,
    ) -> None:
        self._env = env
        self._sink = sink
        self._footer = footer
        self._fps = fps
        self._frame_stride = max(1, frame_stride)
        self._players = players
        self._idle_action = idle_action
        self.frame = 0

    def capture(self, obs: np.ndarray, action: list[int]) -> None:
        """Decorate one emulator frame and optionally write it to the sink."""
        if self.frame % self._frame_stride != 0:
            return
        labels = self._footer(self._env, action, self.frame, self._fps)
        decorated = render_footer_frame(
            obs,
            upper_left=labels.upper_left,
            upper_right=labels.upper_right,
            lower_left=labels.lower_left,
            action=action,
            players=self._players,
        )
        self._sink.write(decorated)

    def step(self, action: list[int]) -> np.ndarray:
        """Step the emulator and capture the resulting frame."""
        obs, *_rest = self._env.step(action)  # type: ignore[attr-defined]
        rgb = np.asarray(obs)
        self.capture(rgb, action)
        self.frame += 1
        return rgb

    def _default_idle(self) -> list[int]:
        if self._idle_action is not None:
            return self._idle_action()
        from retro_harness.actions import idle_action

        return idle_action()

    def idle(self, frames: int) -> np.ndarray:
        """Hold idle input for several frames."""
        obs = np.zeros((1, 1, 3), dtype=np.uint8)
        for _ in range(max(frames, 1)):
            obs = self.step(self._default_idle())
        return obs

    def hold(self, action: list[int], frames: int) -> np.ndarray:
        """Repeat one action for several frames."""
        obs = np.zeros((1, 1, 3), dtype=np.uint8)
        for _ in range(max(frames, 1)):
            obs = self.step(action)
        return obs
