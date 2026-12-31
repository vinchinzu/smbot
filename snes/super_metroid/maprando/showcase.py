"""Map Rando Insane+ Skill Showcase validator, clean snes9x replayer, and video compiler.

Replays every submitted clip independently from its ``entry_state`` on stock
``stable-retro`` snes9x with ZERO RAM writes and ZERO opposing D-pad frames,
evaluates the clip's declarative ``verify_checks`` against read-only bank $7E/$7F
WRAM, captures raw 60 fps RGB frames plus native stereo SNES audio, and renders:

- A 1280x896 @ 60fps H.264 + AAC stereo compilation MP4 in the repo house style
  (4x nearest-neighbor SNES gameplay = 80% of frame; 256px right info strip = 20%
  <= 25%, with a scrolling 12-lane controller input roll and NO drawn gamepad).
- Human-first Showcase v2 HUD & title slates highlighting **why the trick is
  normally impossible**, the visible **destination goal**, and a celebratory
  emerald **GOAL REACHED** badge once Samus clears the door/item/obstacle.
- A plain-English jargon linter in ``validate`` to flag raw hex/RAM/node jargon.
- A contact sheet PNG, individual 1280x896 keyframe PNGs, and a JSON report.

Usage (prepend headless env vars)::

    H="QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy"
    env $H uv run python -m super_metroid.maprando.showcase validate --strict-english
    env $H uv run python -m super_metroid.maprando.showcase render
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import gzip
from hashlib import sha1, sha256
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from retro_harness.controls import SNES_DOWN, SNES_LEFT, SNES_RIGHT, SNES_UP
from retro_harness.video import FrameVideoWriter
from super_metroid import ram
from super_metroid.paths import GAME_DIR
from super_metroid.review.video import input_roll as review_input_roll

REPO_DIR = GAME_DIR.parents[1]
SHOWCASE_DIR = GAME_DIR / "recordings" / "insane_showcase"
CLIPS_DIR = SHOWCASE_DIR / "clips"
KEYFRAMES_DIR = SHOWCASE_DIR / "keyframes"
DEFAULT_OUTPUT_MP4 = SHOWCASE_DIR / "insane_plus_20_tricks_showcase.mp4"
DEFAULT_CONTACT_SHEET = SHOWCASE_DIR / "contact_sheet.png"
DEFAULT_REPORT_JSON = SHOWCASE_DIR / "showcase_report.json"

SCHEMA_VERSION = 1
FPS = 60
SCALE = 4
GAME_W, GAME_H = 256 * SCALE, 224 * SCALE  # 1024 x 896 (80.0% of frame)
SIDE_X, SIDE_W = GAME_W, 256               # 256 x 896 (20.0% <= 25% cap)
CANVAS_W, CANVAS_H = GAME_W + SIDE_W, GAME_H  # 1280 x 896
DEFAULT_CRF = 20

INTRO_FRAMES = 180          # 3.0s intro title card
SLATE_FRAMES = 78           # 1.3s per-trick title slate (readable goal + restriction)
SLATE_CROSSFADE = 8         # smooth fade from slate into frame 0
SLOWMO_CARD_FRAMES = 36     # 0.6s interstitial before optional 0.4x slow-mo
OUTRO_FRAMES = 240          # 4.0s outro summary card
AUDIO_FADE_FRAMES = 6       # 100ms click-free fade at clip edges

VALID_CATEGORIES: tuple[str, ...] = ("movement", "speed", "glitch", "exotic")
CATEGORY_ORDER: dict[str, int] = {cat: i for i, cat in enumerate(VALID_CATEGORIES)}
CATEGORY_LABELS: dict[str, str] = {
    "movement": "MOVEMENT",
    "speed": "SPEED",
    "glitch": "GLITCH",
    "exotic": "EXOTIC",
}
CATEGORY_COLORS: dict[str, tuple[int, int, int]] = {
    "movement": (56, 189, 248),   # electric cyan
    "speed": (251, 191, 36),      # shinespark gold
    "glitch": (192, 132, 252),    # x-ray violet
    "exotic": (251, 113, 133),    # plasma rose
}
VALID_AUTHORS: frozenset[str] = frozenset({
    "tricks-move",
    "tricks-speed",
    "tricks-glitch",
    "tricks-exotic",
})
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_]*$")

# Plain-English jargon patterns flagged in user-facing titles/captions/goals.
_JARGON_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("RAM address", re.compile(r"\$[0-9A-Fa-f]{2,4}")),
    ("hex literal", re.compile(r"\b0x[0-9A-Fa-f]+\b")),
    ("tile coord", re.compile(r"\b(?:r|row|c|col)\s*=?\s*\d+\b", re.IGNORECASE)),
    ("node ID", re.compile(r"\bn\d+\b")),
    ("engine var", re.compile(r"\b(?:gs|pose|mtype|vx|vy)\s*[=:]\s*-?\d+", re.IGNORECASE)),
    ("frame offset", re.compile(r"\bf\+\d+\b", re.IGNORECASE)),
)

# Palette aligned with super_metroid.review.video house style.
BG = (8, 11, 18)
PANEL = (15, 19, 30)
CARD = (10, 14, 23)
BORDER = (36, 48, 74)
DIVIDER = (30, 42, 66)
TEXT = (240, 245, 255)
TEXT_SOFT = (186, 198, 220)
MUTED = (128, 144, 172)
DIM = (76, 90, 118)
GOOD = (74, 222, 128)
GOOD_BRIGHT = (134, 239, 172)
GOOD_BG = (16, 62, 38)
BAD = (248, 113, 113)
GOLD = (251, 191, 36)
CYAN = (56, 189, 248)

# Input roll lanes matching super_metroid.review.video (Super Famicom face colours).
_DPAD, _SHOULDER, _MENU = (205, 214, 232), (186, 152, 250), (150, 160, 182)
_LANES: tuple[tuple[str, int, tuple[int, int, int]], ...] = (
    ("←", 6, _DPAD), ("→", 7, _DPAD), ("↑", 4, _DPAD), ("↓", 5, _DPAD),
    ("Y", 1, (88, 204, 112)), ("B", 0, (240, 204, 64)), ("X", 9, (92, 156, 255)), ("A", 8, (236, 84, 84)),
    ("L", 10, _SHOULDER), ("R", 11, _SHOULDER), ("s", 2, _MENU), ("S", 3, _MENU),
)
_ROLL_CELL = 3
_ROLL_LANE_W = 20
_ROLL_FUTURE = 16
_ROLL_PAST = 120
_ROLL_HEAD_Y = 410
_ROLL_Y = 432
_ROLL_H = (_ROLL_FUTURE + 1 + _ROLL_PAST) * _ROLL_CELL  # 411 px (ends at y=843)
_GOAL_Y = 186
_GOAL_H = 34
_TELEM_Y = 304
_TELEM_H = 96
_PAD = 10
_INNER = SIDE_W - 2 * _PAD  # 236 px

_MONO_FONT_FILES = (
    "/usr/share/fonts/TTF/JetBrainsMonoNerdFont-{}.ttf",
    "/usr/share/fonts/liberation/LiberationMono-{}.ttf",
)
_SANS_FONT_FILES = (
    "/usr/share/fonts/TTF/OpenSans-{}.ttf",
    "/usr/share/fonts/liberation/LiberationSans-{}.ttf",
)
_FONT_CACHE: dict[tuple[str, int, str], Any] = {}

_WALL_JUMP_POSES = frozenset({0x81, 0x82, 0x83, 0x84})
_SPARK_POSES = frozenset({0xC7, 0xC8, 0xC9, 0xCA, 0xCB, 0xCC, 0xCD, 0xCE, 0xCF, 0xD0})
_MORPH_POSES = frozenset({
    0x1D, 0x1E, 0x1F, 0x31, 0x32, 0x37, 0x38, 0x41, 0x42, 0x43, 0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E, 0x7F, 0x80,
})
_CROUCH_POSES = frozenset({0x27, 0x28, 0x71, 0x72, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78})
_KNOCKBACK_POSES = frozenset({0x89, 0x8A, 0x8B, 0x8C, 0xE7, 0xE8})
_CF_POSES = frozenset({0xD3, 0xD4, 0xD7, 0xD8})
_XRAY_POSES = frozenset({0xD5, 0xD6, 0xD9, 0xDA})
_GRAPPLE_POSES = frozenset(range(0xA8, 0xC1))


def _font(size: int, *, bold: bool = False, family: str = "mono", extra_bold: bool = False) -> Any:
    style = "ExtraBold" if extra_bold else ("Bold" if bold else "Regular")
    key = (family, size, style)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    patterns = _SANS_FONT_FILES if family == "sans" else _MONO_FONT_FILES
    fallback_styles = (style, "Bold", "Regular") if style == "ExtraBold" else (style, "Regular")
    for cand_style in fallback_styles:
        for pattern in patterns:
            path = Path(pattern.format(cand_style))
            if path.is_file():
                loaded = ImageFont.truetype(str(path), size)
                _FONT_CACHE[key] = loaded
                return loaded
    loaded = ImageFont.load_default(size=size)
    _FONT_CACHE[key] = loaded
    return loaded


def _parse_int(val: Any, *, field_name: str = "value") -> int:
    if isinstance(val, bool):
        raise ValueError(f"{field_name} must be an int or hex string, got bool")
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        return int(val.strip(), 0)
    raise ValueError(f"{field_name} must be an int or hex string, got {type(val).__name__}")


def _resolve_rom_path(rom_path: str) -> Path:
    p = Path(rom_path)
    if p.is_absolute():
        return p.resolve()
    cand_repo = (REPO_DIR / p).resolve()
    if cand_repo.is_file():
        return cand_repo
    cand_game = (GAME_DIR / p).resolve()
    if cand_game.is_file():
        return cand_game
    return cand_repo


def decode_state_bytes(raw: bytes | np.ndarray) -> bytes:
    """Convert stored ``entry_state`` bytes/array into raw snes9x state bytes."""
    blob = raw.tobytes() if isinstance(raw, np.ndarray) else bytes(raw)
    if len(blob) >= 2 and blob[:2] == b"\x1f\x8b":
        return gzip.decompress(blob)
    return blob


def count_opposing_dpad(buttons: np.ndarray) -> int:
    """Return number of frames pressing UP+DOWN or LEFT+RIGHT simultaneously."""
    arr = np.asarray(buttons)
    if arr.size == 0:
        return 0
    return int(np.count_nonzero(
        ((arr[:, SNES_UP] != 0) & (arr[:, SNES_DOWN] != 0))
        | ((arr[:, SNES_LEFT] != 0) & (arr[:, SNES_RIGHT] != 0))
    ))


def pose_label(pose: int, movement_type: int, speed_counter: int = 0, shinespark_timer: int = 0) -> str:
    """Compact human-readable Samus pose/state label for the live telemetry strip."""
    if pose in _CF_POSES or movement_type == 0x0B:
        return "Crystal Flash"
    if pose in _XRAY_POSES:
        return "X-Ray Scope"
    if pose in _GRAPPLE_POSES or movement_type == 0x16:
        return "Grapple"
    if pose in _SPARK_POSES or movement_type in (0x1A, 0x1B):
        return "Shinespark"
    if pose in (0x83, 0x84):
        return "Wall Latch"
    if movement_type == 0x14 or pose in _WALL_JUMP_POSES:
        return "Wall Jump"
    if movement_type == 0x0F:
        return "Morph / Unmorph"
    if movement_type == 0x10:
        return "Moonwalk"
    if movement_type == 0x0A or pose in _KNOCKBACK_POSES:
        return "Knockback"
    if movement_type == 0x15:
        return "Wall Bonk"
    if movement_type in (0x11, 0x12, 0x13):
        return "Spring Ball"
    if movement_type in (0x04, 0x07, 0x08) or pose in _MORPH_POSES:
        return "Morph Ball"
    if movement_type == 0x05 or pose in _CROUCH_POSES:
        return "Crouch"
    if movement_type == 0x03:
        return "Spin Jump"
    if movement_type == 0x02:
        return "Jump"
    if movement_type == 0x06:
        return "Falling"
    if movement_type == 0x01:
        return "Speed Run" if speed_counter >= 4 else "Running"
    if movement_type in (0x0C, 0x0D, 0x0E, 0x17, 0x18, 0x19):
        return "Turning"
    if movement_type == 0x00:
        return "Spark Ready" if shinespark_timer > 0 else "Standing"
    return "Action"


def _infer_goal_label(verify_checks: Mapping[str, Any], room_id: int) -> str:
    """Fallback plain-English destination goal when ``goal_label`` is omitted."""
    got_item = bool(verify_checks.get("item_collected"))
    exits_room = bool(verify_checks.get("end_room_changed") or verify_checks.get("end_room_id_in"))
    if not exits_room and verify_checks.get("end_room_id") is not None:
        try:
            exits_room = _parse_int(verify_checks["end_room_id"]) != room_id
        except ValueError:
            exits_room = False
    if got_item and exits_room:
        return "Grab Item & Exit Door"
    if got_item:
        return "Collect Item"
    if exits_room:
        return "Exit Room Door"
    dy_max = verify_checks.get("delta_y_max")
    if dy_max is not None and isinstance(dy_max, int) and dy_max <= -150:
        return "Reach Upper Ledge"
    dy_min = verify_checks.get("delta_y_min")
    if dy_min is not None and isinstance(dy_min, int) and dy_min >= 150:
        return "Clip Through Floor"
    return "Reach Destination"


def _format_items_mask(items_mask: int, beams_mask: int) -> list[str]:
    names: list[str] = []
    item_bits = (
        (ram.VARIA_MASK, "Varia"),
        (ram.GRAVITY_MASK, "Gravity"),
        (ram.MORPH_BALL_MASK, "Morph"),
        (ram.BOMBS_MASK, "Bombs"),
        (ram.SPRING_BALL_MASK, "SpringBall"),
        (ram.HI_JUMP_MASK, "HiJump"),
        (ram.SPACE_JUMP_MASK, "SpaceJump"),
        (ram.SPEED_BOOSTER_MASK, "Speed"),
        (ram.SCREW_ATTACK_MASK, "Screw"),
        (ram.GRAPPLE_MASK, "Grapple"),
        (ram.XRAY_MASK, "XRay"),
    )
    beam_bits = (
        (ram.CHARGE_BEAM_MASK, "Charge"),
        (ram.ICE_BEAM_MASK, "Ice"),
        (ram.WAVE_BEAM_MASK, "Wave"),
        (ram.SPAZER_BEAM_MASK, "Spazer"),
        (ram.PLASMA_BEAM_MASK, "Plasma"),
    )
    for mask, label in item_bits:
        if items_mask & mask:
            names.append(label)
    for mask, label in beam_bits:
        if beams_mask & mask:
            names.append(label)
    return names


@dataclass(frozen=True)
class ShowcaseClip:
    """Validated metadata + input payload for one showcase trick clip."""

    slug: str
    title: str
    category: str
    author: str
    rom_path: str
    resolved_rom_path: Path
    rom_sha256: str | None
    tech_names: tuple[str, ...]
    room_id: int
    room_name: str
    loadout_summary: str
    why_impossible: str
    goal_label: str
    caption: str
    highlight_frame: int
    goal_frame: int | None
    verify_checks: dict[str, Any]
    slowmo_window: tuple[int, int] | None
    entry_note: str
    order: int | None
    json_path: Path
    npz_path: Path
    entry_state: bytes
    buttons: np.ndarray  # (N, 12) uint8

    @property
    def num_frames(self) -> int:
        return int(self.buttons.shape[0])


def lint_plain_english(clip: ShowcaseClip) -> list[str]:
    """Return plain-English jargon warnings for user-facing text fields."""
    fields = (
        ("title", clip.title),
        ("goal_label", clip.goal_label),
        ("why_impossible", clip.why_impossible),
        ("loadout_summary", clip.loadout_summary),
        ("caption", clip.caption),
    )
    hits: list[str] = []
    seen: set[tuple[str, str]] = set()
    for field_name, text in fields:
        if not text:
            continue
        for kind, pat in _JARGON_PATTERNS:
            for match in pat.finditer(text):
                token = match.group(0)
                key = (field_name, token)
                if key not in seen:
                    seen.add(key)
                    hits.append(f"{field_name} has {kind} jargon {token!r}")
    return hits


@dataclass(frozen=True)
class FrameTelemetry:
    """Read-only per-frame Samus telemetry sampled from bank $7E/$7F WRAM."""

    frame: int
    room_id: int
    game_state: int
    x: int
    y: int
    vx: float
    vy: float
    hp: int
    max_hp: int
    reserve_hp: int
    pose: int
    movement_type: int
    speed_counter: int
    speed_flag: int
    shinespark_timer: int
    invincibility_timer: int
    collected_items: int
    collected_beams: int
    max_missiles: int
    max_supers: int
    max_power_bombs: int
    item_bits_count: int


@dataclass
class ReplayResult:
    """Complete result of independent clean snes9x replay + verification."""

    clip: ShowcaseClip
    passed: bool
    errors: list[str]
    warnings: list[str]
    jargon_warnings: list[str]
    check_results: list[dict[str, Any]]
    opposing_dpad_frames: int
    rom_sha256_actual: str
    audio_rate: float
    goal_reached_frame: int
    start_telemetry: FrameTelemetry | None
    end_telemetry: FrameTelemetry | None
    telemetry: list[FrameTelemetry] = field(default_factory=list)
    frames_rgb: list[np.ndarray] = field(default_factory=list)
    audio_chunks: list[np.ndarray] = field(default_factory=list)

    def summary_dict(self) -> dict[str, Any]:
        st = self.start_telemetry
        en = self.end_telemetry
        return {
            "slug": self.clip.slug,
            "title": self.clip.title,
            "category": self.clip.category,
            "author": self.clip.author,
            "tech_names": list(self.clip.tech_names),
            "room_id": f"0x{self.clip.room_id:04X}",
            "room_name": self.clip.room_name,
            "loadout_summary": self.clip.loadout_summary,
            "why_impossible": self.clip.why_impossible,
            "goal_label": self.clip.goal_label,
            "caption": self.clip.caption,
            "rom_path": self.clip.rom_path,
            "rom_sha256": self.rom_sha256_actual,
            "frames": self.clip.num_frames,
            "duration_sec": round(self.clip.num_frames / FPS, 3),
            "highlight_frame": self.clip.highlight_frame,
            "goal_reached_frame": self.goal_reached_frame,
            "slowmo_window": list(self.clip.slowmo_window) if self.clip.slowmo_window else None,
            "entry_note": self.clip.entry_note,
            "passed": self.passed,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "jargon_warnings": list(self.jargon_warnings),
            "ram_writes": 0,
            "opposing_dpad_frames": self.opposing_dpad_frames,
            "replay_backend": "stable-retro snes9x",
            "start": None if st is None else {
                "room_id": f"0x{st.room_id:04X}",
                "game_state": st.game_state,
                "x": st.x,
                "y": st.y,
                "hp": st.hp,
                "max_hp": st.max_hp,
                "pose": f"0x{st.pose:04X}",
                "items": _format_items_mask(st.collected_items, st.collected_beams),
            },
            "end": None if en is None else {
                "room_id": f"0x{en.room_id:04X}",
                "game_state": en.game_state,
                "x": en.x,
                "y": en.y,
                "hp": en.hp,
                "max_hp": en.max_hp,
                "pose": f"0x{en.pose:04X}",
                "items": _format_items_mask(en.collected_items, en.collected_beams),
            },
            "verify_checks": list(self.check_results),
        }


def save_showcase_clip(
    out_dir: Path | str,
    *,
    slug: str,
    title: str,
    category: str,
    author: str,
    rom_path: Path | str,
    entry_state: bytes,
    buttons: np.ndarray | Sequence[Sequence[int]],
    tech_names: Sequence[str],
    room_id: int | str,
    room_name: str,
    loadout_summary: str,
    caption: str,
    highlight_frame: int,
    verify_checks: Mapping[str, Any],
    goal_label: str | None = None,
    why_impossible: str | None = None,
    goal_frame: int | None = None,
    slowmo_window: tuple[int, int] | Sequence[int] | None = None,
    entry_note: str = "",
    order: int | None = None,
) -> tuple[Path, Path]:
    """Write a compliant ``<slug>.npz`` + ``<slug>.json`` showcase clip pair."""
    if not SLUG_RE.match(slug):
        raise ValueError(f"invalid clip slug {slug!r} (must match ^[a-z0-9][a-z0-9_]*$)")
    if category not in VALID_CATEGORIES:
        raise ValueError(f"invalid category {category!r} (expected one of {VALID_CATEGORIES})")
    btn = np.asarray(buttons, dtype=np.uint8)
    if btn.ndim != 2 or btn.shape[1] != 12 or btn.shape[0] < 30:
        raise ValueError(f"buttons must have shape (N>=30, 12), got {btn.shape}")
    if np.any(btn > 1):
        raise ValueError("buttons values must be strictly 0 or 1")
    opp = count_opposing_dpad(btn)
    if opp > 0:
        raise ValueError(f"buttons contain {opp} opposing D-pad frames (U+D or L+R)")
    state_raw = decode_state_bytes(entry_state)
    if not state_raw:
        raise ValueError("entry_state is empty")
    if not verify_checks:
        raise ValueError("verify_checks must be non-empty")

    rom_p = Path(rom_path)
    resolved = _resolve_rom_path(str(rom_p))
    try:
        rel_rom = str(resolved.relative_to(REPO_DIR))
    except ValueError:
        rel_rom = str(rom_p)
    rom_digest = sha256(resolved.read_bytes()).hexdigest() if resolved.is_file() else None
    rid = _parse_int(room_id, field_name="room_id")

    dest = Path(out_dir)
    dest.mkdir(parents=True, exist_ok=True)
    npz_path = dest / f"{slug}.npz"
    json_path = dest / f"{slug}.json"

    np.savez_compressed(
        npz_path,
        entry_state=np.frombuffer(state_raw, dtype=np.uint8),
        buttons=np.ascontiguousarray(btn, dtype=np.uint8),
    )

    meta: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "slug": slug,
        "title": str(title).strip(),
        "category": category,
        "author": str(author).strip(),
        "rom_path": rel_rom,
        "rom_sha256": rom_digest,
        "tech_names": [str(t).strip() for t in tech_names if str(t).strip()],
        "room_id": f"0x{rid:04X}",
        "room_name": str(room_name).strip(),
        "loadout_summary": str(loadout_summary).strip(),
        "caption": str(caption).strip(),
        "highlight_frame": max(0, min(int(highlight_frame), int(btn.shape[0]) - 1)),
        "verify_checks": dict(verify_checks),
        "slowmo_window": [int(slowmo_window[0]), int(slowmo_window[1])] if slowmo_window is not None else None,
        "entry_note": str(entry_note).strip(),
    }
    if goal_label is not None and str(goal_label).strip():
        meta["goal_label"] = str(goal_label).strip()
    if why_impossible is not None and str(why_impossible).strip():
        meta["why_impossible"] = str(why_impossible).strip()
    if goal_frame is not None:
        meta["goal_frame"] = max(0, min(int(goal_frame), int(btn.shape[0]) - 1))
    if order is not None:
        meta["order"] = int(order)
    json_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return npz_path, json_path


def load_clip(path: Path | str) -> ShowcaseClip:
    """Load and structurally validate one ``<slug>.json`` + ``<slug>.npz`` pair."""
    p = Path(path)
    if p.suffix == ".npz":
        npz_path, json_path = p, p.with_suffix(".json")
    elif p.suffix == ".json":
        json_path, npz_path = p, p.with_suffix(".npz")
    else:
        json_path, npz_path = p.with_suffix(".json"), p.with_suffix(".npz")
    if not json_path.is_file():
        raise FileNotFoundError(f"missing clip metadata JSON: {json_path}")
    if not npz_path.is_file():
        raise FileNotFoundError(f"missing clip payload NPZ: {npz_path}")

    meta = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(meta, dict):
        raise ValueError(f"{json_path}: root JSON must be an object")

    schema_v = int(meta.get("schema_version", 1))
    if schema_v != SCHEMA_VERSION:
        raise ValueError(f"{json_path}: unsupported schema_version={schema_v}")

    slug = str(meta.get("slug", "")).strip()
    if not slug or not SLUG_RE.match(slug):
        raise ValueError(f"{json_path}: invalid slug {slug!r}")
    if slug != json_path.stem:
        raise ValueError(f"{json_path}: slug {slug!r} does not match filename stem {json_path.stem!r}")

    title = str(meta.get("title", "")).strip()
    if not title:
        raise ValueError(f"{json_path}: title is required")

    category = str(meta.get("category", "")).strip().lower()
    if category not in VALID_CATEGORIES:
        raise ValueError(f"{json_path}: invalid category {category!r} (expected {VALID_CATEGORIES})")

    author = str(meta.get("author", "")).strip()
    if not author:
        raise ValueError(f"{json_path}: author is required")

    rom_path = str(meta.get("rom_path", "")).strip()
    if not rom_path:
        raise ValueError(f"{json_path}: rom_path is required")
    resolved_rom = _resolve_rom_path(rom_path)

    raw_techs = meta.get("tech_names")
    if not isinstance(raw_techs, list) or not raw_techs:
        raise ValueError(f"{json_path}: tech_names must be a non-empty list of strings")
    tech_names = tuple(str(t).strip() for t in raw_techs if str(t).strip())
    if not tech_names:
        raise ValueError(f"{json_path}: tech_names has no non-empty entries")

    room_id = _parse_int(meta.get("room_id"), field_name=f"{json_path}: room_id")
    room_name = str(meta.get("room_name", "")).strip() or "Secret Room"
    loadout_summary = str(meta.get("loadout_summary", "")).strip()
    why_impossible = str(meta.get("why_impossible", "")).strip() or loadout_summary or "Insane+ Restriction"
    caption = str(meta.get("caption", "")).strip()
    if not caption:
        raise ValueError(f"{json_path}: caption is required")

    verify_checks = meta.get("verify_checks")
    if not isinstance(verify_checks, dict) or not verify_checks:
        raise ValueError(f"{json_path}: verify_checks must be a non-empty dict")

    goal_label = str(meta.get("goal_label", "")).strip() or _infer_goal_label(verify_checks, room_id)

    with np.load(npz_path, allow_pickle=False) as payload:
        if "entry_state" not in payload or "buttons" not in payload:
            raise ValueError(f"{npz_path}: must contain 'entry_state' and 'buttons'")
        entry_state = decode_state_bytes(payload["entry_state"])
        buttons = np.asarray(payload["buttons"])

    if not entry_state:
        raise ValueError(f"{npz_path}: entry_state is empty")
    if buttons.ndim != 2 or buttons.shape[1] != 12:
        raise ValueError(f"{npz_path}: buttons must have shape (N, 12), got {buttons.shape}")
    if buttons.shape[0] < 30:
        raise ValueError(f"{npz_path}: buttons has {buttons.shape[0]} frames (< 30 minimum)")
    if not np.issubdtype(buttons.dtype, np.integer) and buttons.dtype != np.bool_:
        raise ValueError(f"{npz_path}: buttons must be integer/uint8, got {buttons.dtype}")
    if int(buttons.min()) < 0 or int(buttons.max()) > 1:
        raise ValueError(f"{npz_path}: buttons values must be in {{0, 1}}")
    buttons_u8 = np.ascontiguousarray(buttons, dtype=np.uint8)

    n_frames = int(buttons_u8.shape[0])
    hl_raw = meta.get("highlight_frame")
    highlight_frame = n_frames // 2 if hl_raw is None else max(0, min(int(hl_raw), n_frames - 1))

    gf_raw = meta.get("goal_frame")
    goal_frame = max(0, min(int(gf_raw), n_frames - 1)) if gf_raw is not None else None

    slowmo_raw = meta.get("slowmo_window")
    slowmo_window: tuple[int, int] | None = None
    if slowmo_raw is not None:
        if not isinstance(slowmo_raw, (list, tuple)) or len(slowmo_raw) != 2:
            raise ValueError(f"{json_path}: slowmo_window must be [start, end] or null")
        s0, s1 = int(slowmo_raw[0]), int(slowmo_raw[1])
        s0 = max(0, min(s0, n_frames - 1))
        s1 = max(s0 + 1, min(s1, n_frames))
        slowmo_window = (s0, s1)

    rom_sha256 = meta.get("rom_sha256")
    rom_sha_str = str(rom_sha256).strip().lower() if rom_sha256 else None
    order_raw = meta.get("order")
    order_val = int(order_raw) if order_raw is not None else None

    return ShowcaseClip(
        slug=slug,
        title=title,
        category=category,
        author=author,
        rom_path=rom_path,
        resolved_rom_path=resolved_rom,
        rom_sha256=rom_sha_str,
        tech_names=tech_names,
        room_id=room_id,
        room_name=room_name,
        loadout_summary=loadout_summary,
        why_impossible=why_impossible,
        goal_label=goal_label,
        caption=caption,
        highlight_frame=highlight_frame,
        goal_frame=goal_frame,
        verify_checks=dict(verify_checks),
        slowmo_window=slowmo_window,
        entry_note=str(meta.get("entry_note", "")).strip(),
        order=order_val,
        json_path=json_path.resolve(),
        npz_path=npz_path.resolve(),
        entry_state=entry_state,
        buttons=buttons_u8,
    )


def discover_clips(
    clips_dir: Path | str = CLIPS_DIR,
    *,
    only: Sequence[str] | None = None,
) -> list[ShowcaseClip]:
    """Discover and canonically sort all clips in ``clips_dir``."""
    root = Path(clips_dir)
    if not root.is_dir():
        return []
    only_set = {s.strip() for s in only if s.strip()} if only else None
    clips: list[ShowcaseClip] = []
    for json_file in sorted(root.glob("*.json")):
        if only_set is not None and json_file.stem not in only_set:
            continue
        clips.append(load_clip(json_file))

    def _sort_key(c: ShowcaseClip) -> tuple[int, int, str]:
        cat_rank = CATEGORY_ORDER.get(c.category, 99)
        explicit_ord = c.order if c.order is not None else 9999
        return (cat_rank, explicit_ord, c.slug)

    clips.sort(key=_sort_key)
    return clips


# ---------------------------------------------------------------------------
# Read-only WRAM telemetry, goal detection & declarative verify_checks
# ---------------------------------------------------------------------------


def _popcount_bytes(data: bytes) -> int:
    return sum(int(b).bit_count() for b in data)


def sample_telemetry(wram: np.ndarray, frame: int) -> FrameTelemetry:
    """Parse one read-only bank $7E/$7F WRAM snapshot into :class:`FrameTelemetry`."""
    st = ram.parse_state(wram, frame=frame)
    vx = (
        float(st.velocity_x)
        + float(st.velocity_x_sub) / 65536.0
        + float(st.momentum_x)
        + float(st.momentum_x_sub) / 65536.0
    )
    if st.facing == ram.FACING_LEFT and vx > 0:
        vx = -vx
    vy_mag = float(st.velocity_y) + float(st.velocity_y_sub) / 65536.0
    if st.vertical_direction == 1:
        vy = -vy_mag
    elif st.vertical_direction == 2:
        vy = vy_mag
    else:
        vy = 0.0
    item_bits = ram.read_item_bits(wram) if len(wram) >= ram.ADDR_ITEM_BITS + 32 else b""
    return FrameTelemetry(
        frame=frame,
        room_id=int(st.room_id),
        game_state=int(st.game_state),
        x=int(st.samus_x),
        y=int(st.samus_y),
        vx=vx,
        vy=vy,
        hp=int(st.health),
        max_hp=int(st.max_health),
        reserve_hp=int(st.reserve_health),
        pose=int(st.pose),
        movement_type=int(st.movement_type),
        speed_counter=int(st.speed_counter),
        speed_flag=int(st.speed_flag),
        shinespark_timer=int(st.shinespark_timer),
        invincibility_timer=int(st.invincibility_timer),
        collected_items=int(st.collected_items),
        collected_beams=int(st.collected_beams),
        max_missiles=int(st.max_missiles),
        max_supers=int(st.max_super_missiles),
        max_power_bombs=int(st.max_power_bombs),
        item_bits_count=_popcount_bytes(item_bits),
    )


def _read_wram_scalar(wram: np.ndarray, addr: int, size: int = 2, *, signed: bool = False) -> int:
    if addr < 0 or addr + size > len(wram):
        raise ValueError(f"WRAM address 0x{addr:X} (size={size}) out of range (len={len(wram)})")
    if size == 1:
        val = int(wram[addr])
        return val - 0x100 if signed and val >= 0x80 else val
    if size == 2:
        val = int(wram[addr]) | (int(wram[addr + 1]) << 8)
        return val - 0x10000 if signed and val >= 0x8000 else val
    raise ValueError(f"wram_check size must be 1 or 2, got {size}")


def _compare_op(actual: int, op: str, expected: int) -> bool:
    if op == "==":
        return actual == expected
    if op == "!=":
        return actual != expected
    if op == ">=":
        return actual >= expected
    if op == "<=":
        return actual <= expected
    if op == ">":
        return actual > expected
    if op == "<":
        return actual < expected
    if op == "&":
        return (actual & expected) != 0
    if op in ("&==0", "&=="):
        return (actual & expected) == 0
    raise ValueError(f"unsupported wram_check operator: {op!r}")


def _frame_collected_item(start: FrameTelemetry, ft: FrameTelemetry) -> bool:
    return (
        (ft.collected_items & ~start.collected_items) != 0
        or (ft.collected_beams & ~start.collected_beams) != 0
        or ft.max_hp > start.max_hp
        or ft.max_missiles > start.max_missiles
        or ft.max_supers > start.max_supers
        or ft.max_power_bombs > start.max_power_bombs
        or ft.item_bits_count > start.item_bits_count
    )


def _did_collect_item(start: FrameTelemetry, trace: Sequence[FrameTelemetry]) -> bool:
    return any(_frame_collected_item(start, ft) for ft in trace)


def detect_goal_frame(
    clip: ShowcaseClip,
    start: FrameTelemetry,
    trace: Sequence[FrameTelemetry],
) -> int:
    """Resolve the frame when the emerald ``GOAL REACHED`` badge activates."""
    n = len(trace)
    if n == 0:
        return 0
    if clip.goal_frame is not None:
        return max(0, min(clip.goal_frame, n - 1))

    # 1. Final-half door exit transition (gs entering 9/10/11 or room change).
    half = n // 2
    door_trigger: int | None = None
    prev_gs = start.game_state
    prev_room = start.room_id
    for idx, ft in enumerate(trace):
        entered_door = (ft.game_state in (9, 10, 11) and prev_gs not in (9, 10, 11)) or (ft.room_id != prev_room)
        if entered_door and idx >= half:
            door_trigger = idx
        prev_gs = ft.game_state
        prev_room = ft.room_id

    # 2. Item collection frame.
    item_trigger: int | None = None
    for idx, ft in enumerate(trace):
        if _frame_collected_item(start, ft):
            item_trigger = idx
            break

    # Pick the culminating payoff (if both item and final door exist, trigger on the final one).
    if door_trigger is not None and item_trigger is not None:
        detected = max(door_trigger, item_trigger)
    elif door_trigger is not None:
        detected = door_trigger
    elif item_trigger is not None:
        detected = item_trigger
    else:
        detected = max(0, n - 45)

    # Ensure at least ~36 frames (0.6s) of visible badge before the clip ends.
    if detected > max(0, n - 36):
        detected = max(0, n - 36)
    return detected


def evaluate_verify_checks(
    checks: Mapping[str, Any],
    start: FrameTelemetry,
    trace: Sequence[FrameTelemetry],
    wram_start: np.ndarray | None = None,
    wram_trace: Sequence[np.ndarray] | None = None,
) -> tuple[bool, list[dict[str, Any]], list[str]]:
    """Evaluate declarative ``verify_checks`` cleanly on a replayed trace."""
    if not trace:
        return False, [], ["empty replay trace"]
    end = trace[-1]
    results: list[dict[str, Any]] = []
    errors: list[str] = []

    def _record(name: str, ok: bool, detail: str) -> None:
        results.append({"check": name, "passed": bool(ok), "detail": detail})
        if not ok:
            errors.append(f"{name}: {detail}")

    end_alive_req = checks.get("end_alive", True)
    allow_zero_hp = bool(checks.get("allow_zero_hp", False))
    if end_alive_req:
        alive_gs = end.game_state not in ram.GS_DEAD
        alive_hp = True if allow_zero_hp else (end.hp > 0)
        ok = alive_gs and alive_hp
        _record(
            "end_alive",
            ok,
            f"gs={end.game_state}, hp={end.hp} (allow_zero_hp={allow_zero_hp})",
        )

    if "end_room_id" in checks and checks["end_room_id"] is not None:
        want = _parse_int(checks["end_room_id"], field_name="end_room_id")
        _record("end_room_id", end.room_id == want, f"got 0x{end.room_id:04X}, want 0x{want:04X}")

    if "end_room_id_in" in checks and checks["end_room_id_in"] is not None:
        wants = [_parse_int(r, field_name="end_room_id_in") for r in checks["end_room_id_in"]]
        _record(
            "end_room_id_in",
            end.room_id in wants,
            f"got 0x{end.room_id:04X}, want one of {[f'0x{w:04X}' for w in wants]}",
        )

    if "end_room_changed" in checks and checks["end_room_changed"] is not None:
        want_chg = bool(checks["end_room_changed"])
        changed = end.room_id != start.room_id
        _record(
            "end_room_changed",
            changed == want_chg,
            f"start=0x{start.room_id:04X} end=0x{end.room_id:04X} changed={changed}",
        )

    for key, actual, cmp_fn, sym in (
        ("end_x_min", end.x, lambda a, b: a >= b, ">="),
        ("end_x_max", end.x, lambda a, b: a <= b, "<="),
        ("end_y_min", end.y, lambda a, b: a >= b, ">="),
        ("end_y_max", end.y, lambda a, b: a <= b, "<="),
        ("end_hp_min", end.hp, lambda a, b: a >= b, ">="),
        ("delta_x_min", end.x - start.x, lambda a, b: a >= b, ">="),
        ("delta_x_max", end.x - start.x, lambda a, b: a <= b, "<="),
        ("delta_y_min", end.y - start.y, lambda a, b: a >= b, ">="),
        ("delta_y_max", end.y - start.y, lambda a, b: a <= b, "<="),
    ):
        if key in checks and checks[key] is not None:
            want = _parse_int(checks[key], field_name=key)
            _record(key, cmp_fn(actual, want), f"got {actual}, want {sym} {want}")

    xs = [ft.x for ft in trace]
    ys = [ft.y for ft in trace]
    for key, actual, cmp_fn, sym in (
        ("peak_x_min", min(xs), lambda a, b: a <= b, "<="),
        ("peak_x_max", max(xs), lambda a, b: a >= b, ">="),
        ("peak_y_min", min(ys), lambda a, b: a <= b, "<="),
        ("peak_y_max", max(ys), lambda a, b: a >= b, ">="),
    ):
        if key in checks and checks[key] is not None:
            want = _parse_int(checks[key], field_name=key)
            _record(key, cmp_fn(actual, want), f"extremum={actual}, want {sym} {want}")

    if checks.get("item_collected") is not None:
        want_item = bool(checks["item_collected"])
        got_item = _did_collect_item(start, trace)
        _record("item_collected", got_item == want_item, f"collected={got_item}, want={want_item}")

    wram_checks = checks.get("wram_checks") or []
    for idx, wc in enumerate(wram_checks):
        when = str(wc.get("when", "end")).strip().lower()
        addr = _parse_int(wc["addr"], field_name=f"wram_checks[{idx}].addr")
        size = int(wc.get("size", 2))
        signed = bool(wc.get("signed", False))
        op = str(wc["op"]).strip()
        expected = _parse_int(wc["value"], field_name=f"wram_checks[{idx}].value")
        label = str(wc.get("label") or f"wram[0x{addr:04X}] {op} {expected}")

        if when == "start":
            if wram_start is None:
                _record(label, False, "wram_start unavailable")
            else:
                val = _read_wram_scalar(wram_start, addr, size, signed=signed)
                _record(label, _compare_op(val, op, expected), f"start=0x{val:X} ({val}) {op} {expected}")
        elif when == "end":
            if not wram_trace:
                _record(label, False, "wram_trace unavailable")
            else:
                val = _read_wram_scalar(wram_trace[-1], addr, size, signed=signed)
                _record(label, _compare_op(val, op, expected), f"end=0x{val:X} ({val}) {op} {expected}")
        elif when == "any":
            if not wram_trace:
                _record(label, False, "wram_trace unavailable")
            else:
                matched_f: int | None = None
                matched_val: int | None = None
                candidates = ([(-1, wram_start)] if wram_start is not None else []) + list(enumerate(wram_trace))
                for f_i, buf in candidates:
                    val = _read_wram_scalar(buf, addr, size, signed=signed)
                    if _compare_op(val, op, expected):
                        matched_f, matched_val = f_i, val
                        break
                if matched_f is not None:
                    _record(label, True, f"matched at f={matched_f} (val={matched_val})")
                else:
                    last_val = _read_wram_scalar(wram_trace[-1], addr, size, signed=signed)
                    _record(label, False, f"never matched (end val={last_val}, want {op} {expected})")
        elif when.startswith("frame:"):
            f_idx = int(when.split(":", 1)[1])
            if not wram_trace or not (0 <= f_idx < len(wram_trace)):
                _record(label, False, f"frame index {f_idx} out of range")
            else:
                val = _read_wram_scalar(wram_trace[f_idx], addr, size, signed=signed)
                _record(label, _compare_op(val, op, expected), f"f={f_idx} val={val} {op} {expected}")
        else:
            _record(label, False, f"unknown wram_check when={when!r}")

    return len(errors) == 0, results, errors


# ---------------------------------------------------------------------------
# Independent Clean stable-retro snes9x Replayer (0 RAM writes)
# ---------------------------------------------------------------------------


class CleanSnes9xReplayer:
    """Context-managed real stock ``stable-retro`` snes9x host for arbitrary ROMs.

    Creates a temporary custom integration directory per ROM SHA-1 so any Map
    Rando or vanilla Super Metroid ``.sfc`` ROM replays on stock snes9x with
    native 60 fps RGB frames, native stereo audio, and ZERO RAM writes.
    """

    def __init__(self) -> None:
        self._tmpdir: tempfile.TemporaryDirectory[str] | None = None
        self._registered: dict[str, str] = {}

    def __enter__(self) -> CleanSnes9xReplayer:
        import stable_retro as retro

        self._tmpdir = tempfile.TemporaryDirectory(prefix="sm_showcase_retro_")
        retro.data.Integrations.add_custom_path(self._tmpdir.name)
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self._tmpdir is not None:
            self._tmpdir.cleanup()
            self._tmpdir = None
        self._registered.clear()

    def _game_name_for_rom(self, rom_path: Path) -> str:
        assert self._tmpdir is not None, "CleanSnes9xReplayer must be used as a context manager"
        resolved = rom_path.resolve()
        key = str(resolved)
        if key in self._registered:
            return self._registered[key]
        rom_bytes = resolved.read_bytes()
        digest = sha1(rom_bytes).hexdigest()
        game_name = f"Showcase_{digest[:12]}-Snes"
        game_dir = Path(self._tmpdir.name) / game_name
        if not game_dir.exists():
            game_dir.mkdir(parents=True, exist_ok=True)
            (game_dir / "rom.sfc").symlink_to(resolved)
            template_dir = GAME_DIR / "custom_integrations" / "SuperMetroid-Snes"
            shutil.copy2(template_dir / "data.json", game_dir / "data.json")
            shutil.copy2(template_dir / "metadata.json", game_dir / "metadata.json")
            (game_dir / "rom.sha").write_text(digest + "\n", encoding="utf-8")
        self._registered[key] = game_name
        return game_name

    def replay(self, clip: ShowcaseClip, *, capture_frames: bool = True) -> ReplayResult:
        """Independently replay ``clip`` on stock snes9x with ZERO RAM writes."""
        import stable_retro as retro

        errors: list[str] = []
        warnings: list[str] = []
        jargon_warnings = lint_plain_english(clip)

        opp = count_opposing_dpad(clip.buttons)
        if opp > 0:
            errors.append(f"opposing D-pad inputs detected on {opp} frame(s)")

        if not clip.resolved_rom_path.is_file():
            errors.append(f"ROM not found: {clip.rom_path} (resolved: {clip.resolved_rom_path})")
            return ReplayResult(
                clip=clip,
                passed=False,
                errors=errors,
                warnings=warnings,
                jargon_warnings=jargon_warnings,
                check_results=[],
                opposing_dpad_frames=opp,
                rom_sha256_actual="",
                audio_rate=31987.0,
                goal_reached_frame=0,
                start_telemetry=None,
                end_telemetry=None,
            )

        rom_sha_actual = sha256(clip.resolved_rom_path.read_bytes()).hexdigest()
        if clip.rom_sha256 and rom_sha_actual != clip.rom_sha256:
            errors.append(f"ROM sha256 mismatch: actual={rom_sha_actual[:12]} expected={clip.rom_sha256[:12]}")

        game_name = self._game_name_for_rom(clip.resolved_rom_path)
        env = retro.make(
            game_name,
            state=retro.State.NONE,
            inttype=retro.data.Integrations.CUSTOM,
            use_restricted_actions=retro.Actions.ALL,
            render_mode="rgb_array",
        )
        telemetry: list[FrameTelemetry] = []
        frames_rgb: list[np.ndarray] = []
        audio_chunks: list[np.ndarray] = []
        wram_trace: list[np.ndarray] = []
        need_wram_trace = bool(clip.verify_checks.get("wram_checks"))
        wram_start: np.ndarray | None = None
        start_telem: FrameTelemetry | None = None
        audio_rate = 31987.0

        try:
            env.reset()
            env.em.set_state(clip.entry_state)
            env.data.update_ram()
            wram_start = ram.read_bank7e_wram(env)
            start_telem = sample_telemetry(wram_start, frame=0)
            audio_rate = float(env.em.get_audio_rate()) * float(FPS) / float(env.em.get_screen_rate())

            for idx in range(clip.num_frames):
                obs, _rew, _term, _trunc, _info = env.step(clip.buttons[idx])
                wram = ram.read_bank7e_wram(env)
                telemetry.append(sample_telemetry(wram, frame=idx))
                if need_wram_trace:
                    wram_trace.append(wram)
                if capture_frames:
                    frames_rgb.append(np.asarray(obs, dtype=np.uint8).copy())
                    audio_chunks.append(np.asarray(env.em.get_audio(), dtype=np.int16).copy())
        finally:
            env.close()

        seen_rooms = {start_telem.room_id} | {ft.room_id for ft in telemetry}
        if clip.room_id not in seen_rooms:
            warnings.append(
                f"declared room_id 0x{clip.room_id:04X} never observed (seen {[f'0x{r:04X}' for r in sorted(seen_rooms)]})"
            )

        if capture_frames and frames_rgb:
            hl_rgb = frames_rgb[clip.highlight_frame]
            if float(hl_rgb.mean()) < 1.5:
                warnings.append(f"highlight_frame {clip.highlight_frame} appears nearly black (mean={hl_rgb.mean():.2f})")

        checks_ok, check_results, check_errors = evaluate_verify_checks(
            clip.verify_checks,
            start_telem,
            telemetry,
            wram_start=wram_start,
            wram_trace=wram_trace if need_wram_trace else None,
        )
        errors.extend(check_errors)
        goal_reached_frame = detect_goal_frame(clip, start_telem, telemetry)

        return ReplayResult(
            clip=clip,
            passed=(len(errors) == 0 and checks_ok),
            errors=errors,
            warnings=warnings,
            jargon_warnings=jargon_warnings,
            check_results=check_results,
            opposing_dpad_frames=opp,
            rom_sha256_actual=rom_sha_actual,
            audio_rate=audio_rate,
            goal_reached_frame=goal_reached_frame,
            start_telemetry=start_telem,
            end_telemetry=telemetry[-1] if telemetry else None,
            telemetry=telemetry,
            frames_rgb=frames_rgb,
            audio_chunks=audio_chunks,
        )


def replay_and_verify_clip(clip: ShowcaseClip, *, capture_frames: bool = True) -> ReplayResult:
    """One-shot independent clean snes9x replay + verification for a single clip."""
    with CleanSnes9xReplayer() as replayer:
        return replayer.replay(clip, capture_frames=capture_frames)


# ---------------------------------------------------------------------------
# Typography & Drawing Helpers
# ---------------------------------------------------------------------------


def _truncate(draw: ImageDraw.ImageDraw, text: str, face: Any, max_w: int) -> str:
    if draw.textlength(text, font=face) <= max_w:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if draw.textlength(text[:mid] + "…", font=face) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…" if lo > 0 else "…"


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, face: Any, max_w: int, max_lines: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    cur = ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if draw.textlength(trial, font=face) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
            if len(lines) == max_lines:
                break
    if len(lines) < max_lines and cur:
        lines.append(cur)
    elif len(lines) == max_lines and cur:
        rejoined = " ".join(words)
        shown = " ".join(lines)
        if len(shown) < len(rejoined):
            lines[-1] = _truncate(draw, lines[-1] + " …", face, max_w)
    return [_truncate(draw, line, face, max_w) for line in lines[:max_lines]]


def _blend_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (
        int(round(a[0] * (1.0 - t) + b[0] * t)),
        int(round(a[1] * (1.0 - t) + b[1] * t)),
        int(round(a[2] * (1.0 - t) + b[2] * t)),
    )


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    face: Any,
    *,
    fill: tuple[int, int, int],
    outline: tuple[int, int, int],
    text_fill: tuple[int, int, int],
    pad_x: int = 8,
    pad_y: int = 3,
    right_align: bool = False,
) -> tuple[int, int, int, int]:
    tw = int(round(draw.textlength(text, font=face)))
    bbox = draw.textbbox((0, 0), text, font=face)
    th = bbox[3] - bbox[1]
    w = tw + 2 * pad_x
    h = th + 2 * pad_y
    x0 = x - w if right_align else x
    y0 = y
    draw.rounded_rectangle((x0, y0, x0 + w, y0 + h), radius=5, fill=fill, outline=outline, width=1)
    draw.text((x0 + pad_x, y0 + pad_y - bbox[1]), text, fill=text_fill, font=face)
    return (x0, y0, x0 + w, y0 + h)


def _scale_game_4x(obs: np.ndarray) -> np.ndarray:
    """Crisp 4x nearest-neighbor upscale of 256x224 SNES gameplay to 1024x896."""
    if obs.shape[:2] == (224, 256):
        return np.repeat(np.repeat(obs, SCALE, axis=0), SCALE, axis=1)
    return np.asarray(Image.fromarray(obs).resize((GAME_W, GAME_H), Image.NEAREST))


def _styled_input_roll(buttons: np.ndarray, frame: int) -> np.ndarray:
    """Scrolling 12-lane controller input roll in house style (NO drawn gamepad)."""
    roll = review_input_roll(
        buttons,
        frame,
        future=_ROLL_FUTURE,
        past=_ROLL_PAST,
        cell=_ROLL_CELL,
        lane_w=_ROLL_LANE_W,
    )
    now_y = _ROLL_FUTURE * _ROLL_CELL
    for past_f in range(30, _ROLL_PAST + 1, 30):
        row_y = now_y + past_f * _ROLL_CELL
        if 0 <= row_y < roll.shape[0]:
            unlit_mask = (roll[row_y, :, 0] == 30) & (roll[row_y, :, 1] == 36) & (roll[row_y, :, 2] == 52)
            roll[row_y, unlit_mask] = (46, 56, 80)
    return roll


# ---------------------------------------------------------------------------
# Sidebar Renderer (256 x 896 = 20.0% of 1280 x 896 frame)
# ---------------------------------------------------------------------------


class ShowcaseSidebar:
    """Caches static clip chrome and stamps live goal/telemetry + scrolling input roll."""

    def __init__(
        self,
        clip: ShowcaseClip,
        index: int,
        total: int,
        *,
        goal_reached_frame: int | None = None,
    ) -> None:
        self.clip = clip
        self.index = index
        self.total = total
        self.accent = CATEGORY_COLORS.get(clip.category, CYAN)
        self.goal_reached_frame = (
            max(0, clip.num_frames - 45) if goal_reached_frame is None else int(goal_reached_frame)
        )
        self._base_frame = self._build_static_canvas()
        self._goal_pending_card = self._build_goal_banner(reached=False)
        self._goal_reached_card = self._build_goal_banner(reached=True)

    def _build_goal_banner(self, *, reached: bool) -> np.ndarray:
        box = Image.new("RGB", (_INNER, _GOAL_H), PANEL)
        d = ImageDraw.Draw(box)
        if reached:
            d.rounded_rectangle((0, 0, _INNER - 1, _GOAL_H - 1), radius=6, fill=GOOD_BG, outline=GOOD, width=2)
            d.text((8, 4), "✓ GOAL REACHED", fill=GOOD_BRIGHT, font=_font(10, bold=True))
            g_face = _font(12, bold=True, family="sans")
            d.text((8, 16), _truncate(d, self.clip.goal_label, g_face, _INNER - 16), fill=TEXT, font=g_face)
        else:
            d.rounded_rectangle((0, 0, _INNER - 1, _GOAL_H - 1), radius=6, fill=CARD, outline=BORDER, width=1)
            d.rectangle((0, 4, 3, _GOAL_H - 4), fill=GOOD)
            d.text((9, 4), "GOAL", fill=GOOD, font=_font(10, bold=True))
            g_face = _font(12, bold=True, family="sans")
            d.text((9, 16), _truncate(d, self.clip.goal_label, g_face, _INNER - 16), fill=TEXT, font=g_face)
        return np.asarray(box, dtype=np.uint8)

    def _build_static_canvas(self) -> np.ndarray:
        canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), BG)
        strip = Image.new("RGB", (SIDE_W, CANVAS_H), PANEL)
        d = ImageDraw.Draw(strip)

        # Left 1px edge line separating crisp gameplay from sidebar.
        d.line((0, 0, 0, CANVAS_H), fill=BORDER, width=1)
        # Top category accent bar.
        d.rectangle((1, 0, SIDE_W, 6), fill=self.accent)

        # Row 1: Trick #N / Total + Category pill.
        d.text((_PAD, 14), f"TRICK {self.index:02d}/{self.total:02d}", fill=TEXT_SOFT, font=_font(13, bold=True))
        cat_text = CATEGORY_LABELS.get(self.clip.category, self.clip.category.upper())
        pill_bg = _blend_rgb(PANEL, self.accent, 0.22)
        _draw_pill(
            d,
            SIDE_W - _PAD,
            11,
            cat_text,
            _font(11, bold=True),
            fill=pill_bg,
            outline=self.accent,
            text_fill=self.accent,
            pad_x=7,
            pad_y=3,
            right_align=True,
        )

        # Row 2: Trick Title (up to 2 lines, auto-fitted cleanly).
        title_font = _font(18, bold=True, family="sans")
        title_lines = _wrap_text(d, self.clip.title, title_font, _INNER, 2)
        if len(title_lines) == 2 and title_lines[1].endswith("…"):
            title_font = _font(15, bold=True, family="sans")
            title_lines = _wrap_text(d, self.clip.title, title_font, _INNER, 2)
        ty = 38
        for line in title_lines:
            d.text((_PAD, ty), line, fill=TEXT, font=title_font)
            ty += 22

        # Row 3: Compact single-row INSANE+ + primary tech pill.
        tag_y = max(84, ty + 4)
        tag_face = _font(10, bold=True)
        box0 = _draw_pill(
            d,
            _PAD,
            tag_y,
            "INSANE+",
            tag_face,
            fill=_blend_rgb(PANEL, GOLD, 0.22),
            outline=GOLD,
            text_fill=GOLD,
            pad_x=5,
            pad_y=2,
        )
        cx = box0[2] + 5
        if self.clip.tech_names:
            rem_w = SIDE_W - _PAD - cx - 10
            if rem_w >= 48:
                t_lbl = _truncate(d, self.clip.tech_names[0], tag_face, rem_w)
                _draw_pill(
                    d,
                    cx,
                    tag_y,
                    t_lbl,
                    tag_face,
                    fill=CARD,
                    outline=BORDER,
                    text_fill=self.accent,
                    pad_x=5,
                    pad_y=2,
                )

        # Divider 1
        d.line((_PAD, 114, SIDE_W - _PAD, 114), fill=DIVIDER)

        # Row 4: Plain-English Room + Why It's Hard (restrictions).
        room_face = _font(14, bold=True, family="sans")
        d.text((_PAD, 119), _truncate(d, self.clip.room_name, room_face, _INNER), fill=TEXT, font=room_face)

        d.text((_PAD, 140), "RESTRICTIONS", fill=MUTED, font=_font(9, bold=True))
        load_face = _font(11)
        load_lines = _wrap_text(d, self.clip.why_impossible, load_face, _INNER, 2)
        ly = 152
        for line in load_lines:
            d.text((_PAD, ly), line, fill=GOLD, font=load_face)
            ly += 14

        # Row 5: Dynamic GOAL banner slot sits at y = _GOAL_Y .. _GOAL_Y + _GOAL_H (186..220).

        # Divider 2
        d.line((_PAD, 226, SIDE_W - _PAD, 226), fill=DIVIDER)

        # Row 6: Plain-English Trick explanation (caption) with vertical accent bar.
        cap_face = _font(12, family="sans")
        cap_step = 15
        cap_lines = _wrap_text(d, self.clip.caption, cap_face, _INNER - 10, 4)
        if len(cap_lines) == 4 and cap_lines[-1].endswith("…"):
            cap_face = _font(11, family="sans")
            cap_step = 13
            cap_lines = _wrap_text(d, self.clip.caption, cap_face, _INNER - 10, 5)
        cy = 232
        bar_end = cy + max(1, len(cap_lines)) * cap_step
        d.rectangle((_PAD, cy + 2, _PAD + 3, min(bar_end, _TELEM_Y - 7)), fill=self.accent)
        for line in cap_lines:
            d.text((_PAD + 9, cy), line, fill=TEXT_SOFT, font=cap_face)
            cy += cap_step

        # Divider 3 before Live Telemetry card
        d.line((_PAD, _TELEM_Y - 4, SIDE_W - _PAD, _TELEM_Y - 4), fill=DIVIDER)

        # Divider 4 + Input Roll header (identical lanes to review/video.py)
        d.line((_PAD, _ROLL_HEAD_Y - 5, SIDE_W - _PAD, _ROLL_HEAD_Y - 5), fill=DIVIDER)
        roll_x = (SIDE_W - len(_LANES) * _ROLL_LANE_W) // 2
        for n, (glyph, _idx, rgb) in enumerate(_LANES):
            gx = roll_x + n * _ROLL_LANE_W + (_ROLL_LANE_W - 2) // 2
            d.text((gx, _ROLL_HEAD_Y), glyph, fill=rgb, font=_font(14, bold=True), anchor="ma")

        # Bottom Clean Verification Badge
        badge_y = _ROLL_Y + _ROLL_H + 8
        d.rounded_rectangle(
            (_PAD, badge_y, SIDE_W - _PAD, CANVAS_H - 8),
            radius=5,
            fill=_blend_rgb(PANEL, GOOD, 0.14),
            outline=_blend_rgb(PANEL, GOOD, 0.48),
            width=1,
        )
        d.text((SIDE_W // 2, badge_y + 7), "CLEAN REPLAY · 0 RAM WRITES", fill=GOOD, font=_font(11, bold=True), anchor="ma")
        d.text((SIDE_W // 2, badge_y + 21), "0 OPPOSING D-PAD · SNES9X", fill=TEXT_SOFT, font=_font(10), anchor="ma")

        canvas.paste(strip, (SIDE_X, 0))
        return np.asarray(canvas, dtype=np.uint8)

    def _render_telemetry_card(
        self,
        telem: FrameTelemetry,
        frame: int,
        *,
        slowmo: bool = False,
        goal_reached: bool = False,
    ) -> np.ndarray:
        card = Image.new("RGB", (_INNER, _TELEM_H), CARD)
        d = ImageDraw.Draw(card)
        outline = GOOD if goal_reached else BORDER
        d.rounded_rectangle((0, 0, _INNER - 1, _TELEM_H - 1), radius=6, fill=CARD, outline=outline, width=1)

        # Line 1: Frame counter + clock / slow-mo / cleared pill
        total = self.clip.num_frames
        d.text((8, 6), f"F {frame + 1:04d}/{total:04d}", fill=TEXT, font=_font(12, bold=True))
        if slowmo:
            _draw_pill(
                d,
                _INNER - 6,
                4,
                "0.4x SLOW-MO",
                _font(10, bold=True),
                fill=_blend_rgb(CARD, GOLD, 0.25),
                outline=GOLD,
                text_fill=GOLD,
                pad_x=5,
                pad_y=2,
                right_align=True,
            )
        elif goal_reached:
            _draw_pill(
                d,
                _INNER - 6,
                4,
                "✓ CLEARED",
                _font(10, bold=True),
                fill=GOOD_BG,
                outline=GOOD,
                text_fill=GOOD_BRIGHT,
                pad_x=5,
                pad_y=2,
                right_align=True,
            )
        else:
            d.text((_INNER - 8, 6), f"{(frame + 1) / FPS:5.2f}s", fill=CYAN, font=_font(12, bold=True), anchor="ra")

        # Line 2: HP + Position
        if telem.hp == 0 and telem.game_state not in ram.GS_DEAD:
            hp_text, hp_col = "HP 0 (ALIVE)", CYAN
        else:
            hp_text = f"HP {telem.hp:03d}/{telem.max_hp:03d}"
            hp_col = BAD if telem.hp <= 30 else (GOLD if telem.hp <= 99 else GOOD)
        d.text((8, 28), hp_text, fill=hp_col, font=_font(12, bold=True))
        d.text((_INNER - 8, 28), f"({telem.x:4d},{telem.y:4d})", fill=TEXT_SOFT, font=_font(11), anchor="ra")

        # Line 3: Velocity + Speed/Spark/CF status
        d.text((8, 49), f"V {telem.vx:+4.1f},{telem.vy:+4.1f}", fill=TEXT_SOFT, font=_font(11))
        if telem.pose in _CF_POSES or telem.movement_type == 0x0B:
            spd_txt, spd_col = "C-FLASH", CATEGORY_COLORS["glitch"]
        elif telem.pose in _SPARK_POSES or telem.movement_type in (0x1A, 0x1B):
            spd_txt, spd_col = "SPARKING", GOLD
        elif telem.shinespark_timer > 0:
            spd_txt, spd_col = f"SPARK {telem.shinespark_timer:3d}f", GOLD
        elif telem.speed_counter >= 4:
            spd_txt, spd_col = f"BLUE Lv{telem.speed_counter}", CYAN
        elif telem.speed_counter > 0:
            spd_txt, spd_col = f"SPD Lv{telem.speed_counter}", TEXT_SOFT
        else:
            spd_txt, spd_col = "SPD Lv0", DIM
        d.text((_INNER - 8, 49), spd_txt, fill=spd_col, font=_font(11, bold=True), anchor="ra")

        # Line 4: Plain-English Pose name + live clock when cleared
        plabel = pose_label(telem.pose, telem.movement_type, telem.speed_counter, telem.shinespark_timer)
        d.text((8, 70), _truncate(d, plabel, _font(12, bold=True), _INNER - 66), fill=self.accent, font=_font(12, bold=True))
        if goal_reached or slowmo:
            d.text((_INNER - 8, 71), f"{(frame + 1) / FPS:5.2f}s", fill=MUTED, font=_font(11), anchor="ra")
        return np.asarray(card, dtype=np.uint8)

    def compose(self, obs: np.ndarray, telem: FrameTelemetry, frame: int, *, slowmo: bool = False) -> np.ndarray:
        """Return one complete 1280x896 RGB showcase frame."""
        goal_reached = (not slowmo) and (frame >= self.goal_reached_frame)
        buf = self._base_frame.copy()
        buf[0:GAME_H, 0:GAME_W] = _scale_game_4x(obs)
        goal_banner = self._goal_reached_card if goal_reached else self._goal_pending_card
        buf[_GOAL_Y:_GOAL_Y + _GOAL_H, SIDE_X + _PAD:SIDE_X + _PAD + _INNER] = goal_banner
        card = self._render_telemetry_card(telem, frame, slowmo=slowmo, goal_reached=goal_reached)
        buf[_TELEM_Y:_TELEM_Y + _TELEM_H, SIDE_X + _PAD:SIDE_X + _PAD + _INNER] = card
        roll = _styled_input_roll(self.clip.buttons, frame)
        roll_x = SIDE_X + (SIDE_W - roll.shape[1]) // 2
        buf[_ROLL_Y:_ROLL_Y + roll.shape[0], roll_x:roll_x + roll.shape[1]] = roll
        return buf


def render_showcase_frame(
    result: ReplayResult,
    frame: int,
    *,
    index: int = 1,
    total: int = 1,
    slowmo: bool = False,
) -> np.ndarray:
    """Render one standalone 1280x896 frame for a replayed clip (e.g. keyframe PNG)."""
    if not result.frames_rgb:
        raise ValueError(f"clip {result.clip.slug} has no captured RGB frames")
    idx = max(0, min(frame, len(result.frames_rgb) - 1))
    sidebar = ShowcaseSidebar(
        result.clip,
        index=index,
        total=total,
        goal_reached_frame=result.goal_reached_frame,
    )
    return sidebar.compose(result.frames_rgb[idx], result.telemetry[idx], idx, slowmo=slowmo)


# ---------------------------------------------------------------------------
# Editorial Cards: Intro, Per-Trick Title Slate, Slow-Mo Card, Outro, Contact Sheet
# ---------------------------------------------------------------------------


def _make_grid_bg(w: int, h: int, accent: tuple[int, int, int] = CYAN) -> Image.Image:
    """Subtle dark sci-fi grid backdrop for title/outro cards."""
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    arr[:, :, 0] = np.clip(7 + 8 * (1.0 - ys), 0, 255).astype(np.uint8)
    arr[:, :, 1] = np.clip(10 + 11 * (1.0 - ys), 0, 255).astype(np.uint8)
    arr[:, :, 2] = np.clip(18 + 18 * (1.0 - ys), 0, 255).astype(np.uint8)
    arr[::32, :, :] = np.clip(arr[::32, :, :].astype(np.int16) + 7, 0, 255).astype(np.uint8)
    arr[:, ::32, :] = np.clip(arr[:, ::32, :].astype(np.int16) + 7, 0, 255).astype(np.uint8)
    img = Image.fromarray(arr)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w, 5), fill=accent)
    d.rectangle((0, h - 5, w, h), fill=accent)
    return img


def render_intro_card(results: Sequence[ReplayResult]) -> np.ndarray:
    """Render the 1280x896 Intro Title Card."""
    img = _make_grid_bg(CANVAS_W, CANVAS_H, accent=GOLD)

    thumbs = [r.frames_rgb[r.clip.highlight_frame] for r in results if r.frames_rgb]
    if thumbs:
        strip_n = min(8, len(thumbs))
        tile_w = CANVAS_W // strip_n
        tile_h = int(round(tile_w * 224 / 256))
        y_top = CANVAS_H - tile_h - 68
        for k in range(strip_n):
            pick = thumbs[(k * len(thumbs)) // strip_n]
            t_img = Image.fromarray(pick).resize((tile_w - 8, tile_h), Image.NEAREST)
            arr = (np.asarray(t_img, dtype=np.float32) * 0.42).astype(np.uint8)
            img.paste(Image.fromarray(arr), (k * tile_w + 4, y_top))
            d_tmp = ImageDraw.Draw(img)
            d_tmp.rectangle((k * tile_w + 4, y_top, (k + 1) * tile_w - 4, y_top + tile_h), outline=BORDER, width=1)

    d = ImageDraw.Draw(img)
    cx = CANVAS_W // 2

    cat_counts = Counter(r.clip.category for r in results)
    pill_specs = [(cat, f"{CATEGORY_LABELS[cat]}  {cat_counts.get(cat, 0)}") for cat in VALID_CATEGORIES]
    pill_face = _font(15, bold=True)
    pill_widths = [int(round(d.textlength(lbl, font=pill_face))) + 24 for _cat, lbl in pill_specs]
    total_pw = sum(pill_widths) + 16 * (len(pill_specs) - 1)
    px = cx - total_pw // 2
    for (cat, lbl), pw in zip(pill_specs, pill_widths):
        col = CATEGORY_COLORS[cat]
        _draw_pill(
            d,
            px,
            92,
            lbl,
            pill_face,
            fill=_blend_rgb(BG, col, 0.2),
            outline=col,
            text_fill=col,
            pad_x=12,
            pad_y=6,
        )
        px += pw + 16

    d.text((cx, 198), "SUPER METROID MAP RANDO", fill=TEXT, font=_font(58, extra_bold=True, family="sans"), anchor="ma")
    d.text((cx, 274), "INSANE+ SKILL SHOWCASE", fill=GOLD, font=_font(46, extra_bold=True, family="sans"), anchor="ma")
    d.rectangle((cx - 320, 352, cx + 320, 356), fill=CYAN)

    n_tricks = len(results)
    total_frames = sum(r.clip.num_frames for r in results)
    d.text(
        (cx, 386),
        f"{n_tricks} IMPOSSIBLE ROOMS CLEARED  ·  {total_frames:,} GAMEPLAY FRAMES",
        fill=TEXT_SOFT,
        font=_font(22, bold=True),
        anchor="ma",
    )
    d.text(
        (cx, 430),
        "Every trick reaches a real door, item, or escape — replayed live on snes9x",
        fill=MUTED,
        font=_font(18, family="sans"),
        anchor="ma",
    )

    seal_text = "100% CLEAN INPUTS · 0 RAM WRITES · 0 OPPOSING D-PAD · 60 FPS"
    seal_face = _font(15, bold=True)
    seal_w = int(round(d.textlength(seal_text, font=seal_face))) + 36
    _draw_pill(
        d,
        cx - seal_w // 2,
        490,
        seal_text,
        seal_face,
        fill=_blend_rgb(BG, GOOD, 0.16),
        outline=GOOD,
        text_fill=GOOD,
        pad_x=18,
        pad_y=10,
    )

    d.text(
        (cx, CANVAS_H - 36),
        "MAP RANDOMIZER v123b  ·  INSANE+ PRESET (231 TECHS · 432 NOTABLES)",
        fill=MUTED,
        font=_font(14, bold=True),
        anchor="ma",
    )
    return np.asarray(img, dtype=np.uint8)


def _render_title_slate_base(result: ReplayResult, *, index: int, total: int) -> tuple[np.ndarray, tuple[int, int, int, int, tuple[int, int, int]]]:
    """Build static per-trick title slate ONCE per clip; returns (canvas_rgb, progress_bar_spec)."""
    clip = result.clip
    accent = CATEGORY_COLORS.get(clip.category, CYAN)
    hl_obs = result.frames_rgb[clip.highlight_frame] if result.frames_rgb else np.zeros((224, 256, 3), dtype=np.uint8)

    bg_img = Image.fromarray(hl_obs).resize((CANVAS_W, CANVAS_H), Image.NEAREST).filter(ImageFilter.GaussianBlur(radius=6))
    bg_arr = (np.asarray(bg_img, dtype=np.float32) * 0.28).astype(np.uint8)
    canvas = Image.fromarray(bg_arr)
    d = ImageDraw.Draw(canvas)

    cw, ch = 960, 470
    x0 = (CANVAS_W - cw) // 2
    y0 = (CANVAS_H - ch) // 2
    x1, y1 = x0 + cw, y0 + ch
    d.rounded_rectangle((x0, y0, x1, y1), radius=14, fill=(13, 18, 29), outline=accent, width=3)
    d.rectangle((x0 + 3, y0 + 3, x1 - 3, y0 + 11), fill=accent)

    # Header row: TRICK #N / TOTAL + Category pill
    d.text((x0 + 34, y0 + 32), f"TRICK  {index:02d} / {total:02d}", fill=TEXT_SOFT, font=_font(20, bold=True))
    cat_lbl = CATEGORY_LABELS.get(clip.category, clip.category.upper())
    _draw_pill(
        d,
        x1 - 34,
        y0 + 26,
        f"INSANE+  ·  {cat_lbl}",
        _font(16, bold=True),
        fill=_blend_rgb(CARD, accent, 0.24),
        outline=accent,
        text_fill=accent,
        pad_x=12,
        pad_y=5,
        right_align=True,
    )

    # Big Title
    t_face = _font(40, extra_bold=True, family="sans")
    t_lines = _wrap_text(d, clip.title, t_face, cw - 68, 2)
    if len(t_lines) == 2 and t_lines[1].endswith("…"):
        t_face = _font(32, extra_bold=True, family="sans")
        t_lines = _wrap_text(d, clip.title, t_face, cw - 68, 2)
    ty = y0 + 82
    for line in t_lines:
        d.text((x0 + 34, ty), line, fill=TEXT, font=t_face)
        ty += 46

    # Two prominent side-by-side human-first boxes: WHY IT'S IMPOSSIBLE + GOAL
    box_y = max(y0 + 178, ty + 8)
    box_h = 68
    half_w = (cw - 68 - 18) // 2

    # Left box: Restrictions / Why Normally Impossible
    lx0, lx1 = x0 + 34, x0 + 34 + half_w
    d.rounded_rectangle((lx0, box_y, lx1, box_y + box_h), radius=8, fill=CARD, outline=_blend_rgb(CARD, GOLD, 0.65), width=2)
    d.text((lx0 + 14, box_y + 10), "WHY IT'S IMPOSSIBLE", fill=GOLD, font=_font(12, bold=True))
    why_face = _font(17, bold=True, family="sans")
    d.text((lx0 + 14, box_y + 32), _truncate(d, clip.why_impossible, why_face, half_w - 28), fill=TEXT, font=why_face)

    # Right box: Destination Goal
    rx0, rx1 = lx1 + 18, x1 - 34
    d.rounded_rectangle((rx0, box_y, rx1, box_y + box_h), radius=8, fill=GOOD_BG, outline=GOOD, width=2)
    d.text((rx0 + 14, box_y + 10), "GOAL", fill=GOOD_BRIGHT, font=_font(12, bold=True))
    goal_face = _font(18, bold=True, family="sans")
    d.text((rx0 + 14, box_y + 31), _truncate(d, clip.goal_label, goal_face, half_w - 28), fill=TEXT, font=goal_face)

    # Room + Duration + Tech tag row (plain English, no raw room hex!)
    meta_y = box_y + box_h + 18
    room_str = f"{clip.room_name}   ·   {clip.num_frames / FPS:.1f}s"
    d.text((x0 + 34, meta_y), _truncate(d, room_str, _font(18, bold=True, family="sans"), cw - 340), fill=TEXT, font=_font(18, bold=True, family="sans"))
    if clip.tech_names:
        _draw_pill(
            d,
            x1 - 34,
            meta_y - 2,
            _truncate(d, clip.tech_names[0], _font(13, bold=True), 280),
            _font(13, bold=True),
            fill=CARD,
            outline=BORDER,
            text_fill=accent,
            pad_x=10,
            pad_y=4,
            right_align=True,
        )

    # Divider + Plain-English Caption
    div_y = meta_y + 34
    d.line((x0 + 34, div_y, x1 - 34, div_y), fill=DIVIDER)
    cap_lines = _wrap_text(d, clip.caption, _font(18, family="sans"), cw - 68, 3)
    cy = div_y + 14
    for line in cap_lines:
        d.text((x0 + 34, cy), line, fill=TEXT_SOFT, font=_font(18, family="sans"))
        cy += 25

    # Progress bar track
    bar_x0, bar_x1 = x0 + 34, x1 - 34
    bar_y = y1 - 24
    d.rounded_rectangle((bar_x0, bar_y, bar_x1, bar_y + 6), radius=3, fill=DIVIDER)
    return np.asarray(canvas, dtype=np.uint8), (bar_x0, bar_y, bar_x1, bar_y + 6, accent)


def _stamp_slate_progress(
    base_rgb: np.ndarray,
    bar_spec: tuple[int, int, int, int, tuple[int, int, int]],
    progress: float,
) -> np.ndarray:
    bar_x0, bar_y0, bar_x1, bar_y1, accent = bar_spec
    out = base_rgb.copy()
    fill_w = max(8, int(round((bar_x1 - bar_x0) * max(0.0, min(1.0, progress)))))
    out[bar_y0:bar_y1 + 1, bar_x0:min(bar_x1, bar_x0 + fill_w)] = accent
    return out


def render_title_slate(
    result: ReplayResult,
    *,
    index: int,
    total: int,
    progress: float = 0.5,
) -> np.ndarray:
    """Render one 1280x896 per-trick transition title slate over dimmed highlight art."""
    base_rgb, bar_spec = _render_title_slate_base(result, index=index, total=total)
    return _stamp_slate_progress(base_rgb, bar_spec, progress)


def render_slowmo_card(
    result: ReplayResult,
    start_f: int,
    end_f: int,
    *,
    sidebar: ShowcaseSidebar | None = None,
    index: int = 1,
    total: int = 1,
) -> np.ndarray:
    """Brief interstitial slate introducing an optional 0.4x slow-mo replay."""
    sb = sidebar or ShowcaseSidebar(
        result.clip,
        index=index,
        total=total,
        goal_reached_frame=result.goal_reached_frame,
    )
    idx = max(0, min(start_f, len(result.frames_rgb) - 1))
    base = sb.compose(result.frames_rgb[idx], result.telemetry[idx], idx, slowmo=True)
    obs = result.frames_rgb[idx]
    bg = Image.fromarray(_scale_game_4x(obs)).filter(ImageFilter.GaussianBlur(radius=3))
    arr = base.copy()
    arr[0:GAME_H, 0:GAME_W] = (np.asarray(bg, dtype=np.float32) * 0.40).astype(np.uint8)
    img = Image.fromarray(arr)
    d = ImageDraw.Draw(img)
    cx, cy = GAME_W // 2, GAME_H // 2
    d.rounded_rectangle((cx - 290, cy - 82, cx + 290, cy + 82), radius=12, fill=(14, 18, 28), outline=GOLD, width=3)
    d.text((cx, cy - 42), "0.4x SLOW-MO REPLAY", fill=GOLD, font=_font(34, extra_bold=True, family="sans"), anchor="ma")
    d.text(
        (cx, cy + 16),
        f"{result.clip.title}  ·  {(end_f - start_f) / FPS:.1f}s highlight",
        fill=TEXT_SOFT,
        font=_font(16, bold=True),
        anchor="ma",
    )
    return np.asarray(img, dtype=np.uint8)


def render_outro_card(results: Sequence[ReplayResult]) -> np.ndarray:
    """Render the 1280x896 Outro Summary Card listing all verified tricks."""
    img = _make_grid_bg(CANVAS_W, CANVAS_H, accent=GOOD)
    d = ImageDraw.Draw(img)
    cx = CANVAS_W // 2

    d.text((cx, 30), "INSANE+ SKILL SHOWCASE — ALL GOALS CLEARED", fill=TEXT, font=_font(34, extra_bold=True, family="sans"), anchor="ma")
    total_frames = sum(r.clip.num_frames for r in results)
    d.text(
        (cx, 78),
        f"{len(results)} NEW CLEAN TRICKS  ·  {total_frames:,} FRAMES ({total_frames / FPS:.1f}s GAMEPLAY)  ·  4 CATEGORIES",
        fill=GOLD,
        font=_font(17, bold=True),
        anchor="ma",
    )
    d.line((48, 110, CANVAS_W - 48, 110), fill=DIVIDER, width=2)

    n = len(results)
    cols = 2 if n <= 24 else 3
    rows_per_col = max(1, (n + cols - 1) // cols)
    margin_x = 48
    gap_x = 24
    col_w = (CANVAS_W - 2 * margin_x - gap_x * (cols - 1)) // cols
    list_top = 128
    list_h = CANVAS_H - 236
    row_h = min(50, max(26, list_h // rows_per_col))
    title_size = 13 if cols >= 3 else (15 if row_h >= 34 else (13 if row_h >= 28 else 12))
    meta_size = 11 if cols >= 3 else (12 if row_h >= 34 else 11)
    t_face = _font(title_size, bold=True, family="sans")
    m_face = _font(meta_size)

    for idx, res in enumerate(results):
        col = idx // rows_per_col
        row = idx % rows_per_col
        x = margin_x + col * (col_w + gap_x)
        y = list_top + row * row_h
        accent = CATEGORY_COLORS.get(res.clip.category, CYAN)
        d.rounded_rectangle((x, y, x + col_w, y + row_h - 5), radius=5, fill=CARD, outline=DIVIDER, width=1)
        d.rectangle((x, y + 2, x + 5, y + row_h - 7), fill=accent)
        mid_y = y + (row_h - 5) // 2
        d.text((x + 14, mid_y), f"{idx + 1:02d}", fill=accent, font=_font(meta_size, bold=True), anchor="lm")
        if cols == 2:
            goal_txt = _truncate(d, f"✓ {res.clip.goal_label}", m_face, 170)
            d.text((x + col_w - 10, mid_y), goal_txt, fill=GOOD, font=m_face, anchor="rm")
            max_title_w = col_w - 224
        else:
            d.text((x + col_w - 10, mid_y), f"{res.clip.num_frames:3d}f", fill=MUTED, font=m_face, anchor="rm")
            max_title_w = col_w - 94
        d.text((x + 42, mid_y), _truncate(d, res.clip.title, t_face, max_title_w), fill=TEXT, font=t_face, anchor="lm")

    seal_y = CANVAS_H - 86
    d.rounded_rectangle(
        (cx - 430, seal_y, cx + 430, seal_y + 52),
        radius=8,
        fill=_blend_rgb(BG, GOOD, 0.14),
        outline=GOOD,
        width=2,
    )
    d.text(
        (cx, seal_y + 26),
        "100% Clean Inputs · 0 RAM Writes · 0 Opposing D-Pad · Real snes9x",
        fill=GOOD,
        font=_font(20, bold=True),
        anchor="mm",
    )
    return np.asarray(img, dtype=np.uint8)


def render_contact_sheet(
    results: Sequence[ReplayResult],
    out_path: Path | str,
    *,
    columns: int = 4,
) -> Path:
    """Render a visual contact sheet PNG of every clip's highlight frame."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    n = len(results)
    cols = max(1, min(columns, max(1, n)))
    rows = max(1, (n + cols - 1) // cols)

    header_h = 76
    cell_w, cell_h = 276, 304
    pad = 12
    sheet_w = pad + cols * (cell_w + pad)
    sheet_h = header_h + pad + rows * (cell_h + pad)

    sheet = Image.new("RGB", (sheet_w, sheet_h), BG)
    d = ImageDraw.Draw(sheet)
    d.rectangle((0, 0, sheet_w, 4), fill=GOLD)
    passed_n = sum(1 for r in results if r.passed)
    d.text(
        (pad + 4, 16),
        "SUPER METROID MAP RANDO — INSANE+ SHOWCASE CONTACT SHEET",
        fill=TEXT,
        font=_font(22, extra_bold=True, family="sans"),
    )
    d.text(
        (pad + 4, 46),
        f"{passed_n}/{n} VERIFIED CLEAN CLIPS  ·  0 RAM WRITES  ·  0 OPPOSING D-PAD  ·  REAL SNES9X",
        fill=GOOD if passed_n == n else GOLD,
        font=_font(13, bold=True),
    )

    for idx, res in enumerate(results):
        c = idx % cols
        r = idx // cols
        x = pad + c * (cell_w + pad)
        y = header_h + pad + r * (cell_h + pad)
        clip = res.clip
        accent = CATEGORY_COLORS.get(clip.category, CYAN)

        d.rounded_rectangle((x, y, x + cell_w, y + cell_h), radius=6, fill=PANEL, outline=accent if res.passed else BAD, width=2)
        d.rectangle((x + 2, y + 2, x + cell_w - 2, y + 7), fill=accent)

        obs = res.frames_rgb[clip.highlight_frame] if res.frames_rgb else np.zeros((224, 256, 3), dtype=np.uint8)
        thumb = Image.fromarray(obs)
        if thumb.size != (256, 224):
            thumb = thumb.resize((256, 224), Image.NEAREST)
        sheet.paste(thumb, (x + 10, y + 12))

        ty = y + 240
        title_txt = f"#{idx + 1:02d} {clip.title}"
        d.text((x + 10, ty), _truncate(d, title_txt, _font(13, bold=True, family="sans"), cell_w - 20), fill=TEXT, font=_font(13, bold=True, family="sans"))
        meta_txt = f"{clip.room_name} · {CATEGORY_LABELS.get(clip.category, clip.category)}"
        d.text((x + 10, ty + 20), _truncate(d, meta_txt, _font(11), cell_w - 64), fill=TEXT_SOFT, font=_font(11))
        d.text((x + cell_w - 10, ty + 20), f"{clip.num_frames / FPS:.1f}s", fill=MUTED, font=_font(11), anchor="ra")
        goal_txt = f"✓ {clip.goal_label}"
        status_txt = "PASS" if res.passed else "FAIL"
        status_col = GOOD if res.passed else BAD
        d.text((x + 10, ty + 38), _truncate(d, goal_txt, _font(11), cell_w - 64), fill=GOOD_BRIGHT, font=_font(11))
        d.text((x + cell_w - 10, ty + 38), status_txt, fill=status_col, font=_font(11, bold=True), anchor="ra")

    sheet.save(out)
    return out


# ---------------------------------------------------------------------------
# Master Compilation Renderer (1280x896 @ 60fps H.264 + AAC stereo)
# ---------------------------------------------------------------------------


def _apply_audio_fades(chunks: Sequence[np.ndarray], fade_frames: int = AUDIO_FADE_FRAMES) -> list[np.ndarray]:
    """Apply smooth short fade-in/fade-out at clip edges to prevent splice clicks."""
    n = len(chunks)
    if n == 0:
        return []
    out = [np.asarray(c, dtype=np.int16).copy() for c in chunks]
    edge = min(fade_frames, n // 2)
    if edge <= 0:
        return out
    in_total = sum(len(out[k]) for k in range(edge))
    if in_total > 0:
        pos = 0
        for k in range(edge):
            m = len(out[k])
            if m:
                ramp = np.linspace(pos / in_total, (pos + m) / in_total, m, dtype=np.float32)[:, None]
                out[k] = np.round(out[k].astype(np.float32) * ramp).astype(np.int16)
                pos += m
    out_total = sum(len(out[n - edge + k]) for k in range(edge))
    if out_total > 0:
        pos = 0
        for k in range(edge):
            idx = n - edge + k
            m = len(out[idx])
            if m:
                ramp = np.linspace(1.0 - pos / out_total, 1.0 - (pos + m) / out_total, m, dtype=np.float32)[:, None]
                out[idx] = np.round(out[idx].astype(np.float32) * ramp).astype(np.int16)
                pos += m
    return out


def _slowmo_frame_indices(start_f: int, end_f: int) -> list[int]:
    """Exact 0.4x speed (2.5x duration) frame sequence via 2-3-2-3 repetition."""
    out: list[int] = []
    for k, src_f in enumerate(range(start_f, end_f)):
        repeats = 2 if (k % 2 == 0) else 3
        out.extend([src_f] * repeats)
    return out


def _fade_frame(frame: np.ndarray, alpha: float) -> np.ndarray:
    if alpha >= 0.999:
        return frame
    if alpha <= 0.001:
        return np.zeros_like(frame)
    return np.clip(np.round(frame.astype(np.float32) * alpha), 0, 255).astype(np.uint8)


def _blend_frames(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    return np.clip(
        np.round(a.astype(np.float32) * (1.0 - t) + b.astype(np.float32) * t),
        0,
        255,
    ).astype(np.uint8)


class _SyncedShowcaseWriter:
    """Wraps FrameVideoWriter with exact video<->audio sample-count synchronization."""

    def __init__(self, out_path: Path, audio_rate: float, *, crf: int = DEFAULT_CRF) -> None:
        self.audio_rate = float(audio_rate)
        self.samples_per_frame = self.audio_rate / float(FPS)
        self.video_frames = 0
        self.audio_samples = 0
        self._writer = FrameVideoWriter(
            out_path,
            width=CANVAS_W,
            height=CANVAS_H,
            fps=FPS,
            scale=1,
            crf=crf,
            preset="medium",
            audio_rate=int(round(self.audio_rate)),
            audio_bitrate="160k",
        )

    def __enter__(self) -> _SyncedShowcaseWriter:
        self._writer.__enter__()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self._writer.__exit__(exc_type, exc, tb)

    def write_silent(self, frame: np.ndarray) -> None:
        self.video_frames += 1
        target_samples = int(round(self.video_frames * self.samples_per_frame))
        need = max(0, target_samples - self.audio_samples)
        silence = np.zeros((need, 2), dtype=np.int16)
        self._writer.write(frame, audio=silence)
        self.audio_samples += need

    def write_live(self, frame: np.ndarray, audio_chunk: np.ndarray) -> None:
        self.video_frames += 1
        chunk = np.asarray(audio_chunk, dtype=np.int16)
        if chunk.ndim == 1:
            chunk = np.stack([chunk, chunk], axis=1)
        self._writer.write(frame, audio=chunk)
        self.audio_samples += int(chunk.shape[0])


def build_showcase(
    clips_dir: Path | str = CLIPS_DIR,
    *,
    output_mp4: Path | str = DEFAULT_OUTPUT_MP4,
    contact_sheet_path: Path | str = DEFAULT_CONTACT_SHEET,
    keyframes_dir: Path | str = KEYFRAMES_DIR,
    report_path: Path | str = DEFAULT_REPORT_JSON,
    only: Sequence[str] | None = None,
    min_clips: int = 1,
    strict: bool = True,
    strict_english: bool = False,
    crf: int = DEFAULT_CRF,
    include_intro: bool = True,
    include_slates: bool = True,
    include_outro: bool = True,
) -> dict[str, Any]:
    """Replay, verify, and compile all showcase clips into master MP4 + preview PNGs."""
    clips = discover_clips(clips_dir, only=only)
    if not clips:
        raise ValueError(f"no showcase clips found in {clips_dir}")

    all_results: list[ReplayResult] = []
    verified: list[ReplayResult] = []
    with CleanSnes9xReplayer() as replayer:
        for clip in clips:
            res = replayer.replay(clip, capture_frames=True)
            all_results.append(res)
            if strict_english and res.jargon_warnings:
                res.errors.extend(f"jargon: {w}" for w in res.jargon_warnings)
                res.passed = False
            if res.passed:
                verified.append(res)
            elif strict:
                raise RuntimeError(f"clip {clip.slug!r} failed clean verification: {'; '.join(res.errors)}")

    if len(verified) < min_clips:
        raise RuntimeError(f"only {len(verified)} verified clips (< min_clips={min_clips})")

    out_mp4 = Path(output_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    kf_dir = Path(keyframes_dir)
    if kf_dir.exists():
        for old_png in kf_dir.glob("*.png"):
            old_png.unlink()
    kf_dir.mkdir(parents=True, exist_ok=True)

    # 1. Contact sheet PNG (all verified clips)
    sheet_out = render_contact_sheet(verified, contact_sheet_path)

    # 2. Individual full-resolution 1280x896 keyframe PNGs + master MP4
    audio_rate = verified[0].audio_rate if verified else 31987.0
    intro_img = render_intro_card(verified)
    outro_img = render_outro_card(verified)
    keyframe_paths: list[str] = []

    with _SyncedShowcaseWriter(out_mp4, audio_rate=audio_rate, crf=crf) as writer:
        if include_intro:
            for f in range(INTRO_FRAMES):
                if f < 18:
                    frame = _fade_frame(intro_img, (f + 1) / 18.0)
                elif f >= INTRO_FRAMES - 12:
                    frame = _fade_frame(intro_img, (INTRO_FRAMES - 1 - f) / 12.0)
                else:
                    frame = intro_img
                writer.write_silent(frame)

        total = len(verified)
        for idx_0, res in enumerate(verified):
            idx = idx_0 + 1
            clip = res.clip
            sidebar = ShowcaseSidebar(
                clip,
                index=idx,
                total=total,
                goal_reached_frame=res.goal_reached_frame,
            )

            # Save individual 1280x896 keyframe PNG at highlight_frame
            hl_idx = clip.highlight_frame
            hl_full = sidebar.compose(res.frames_rgb[hl_idx], res.telemetry[hl_idx], hl_idx, slowmo=False)
            kf_path = kf_dir / f"{idx:02d}_{clip.slug}.png"
            Image.fromarray(hl_full).save(kf_path)
            keyframe_paths.append(str(kf_path))

            first_game_frame = sidebar.compose(res.frames_rgb[0], res.telemetry[0], 0, slowmo=False)

            # Per-trick title slate (pre-rendered base cached once per clip for 3x faster encode)
            if include_slates:
                slate_base, bar_spec = _render_title_slate_base(res, index=idx, total=total)
                for f in range(SLATE_FRAMES):
                    progress = (f + 1) / float(SLATE_FRAMES)
                    slate = _stamp_slate_progress(slate_base, bar_spec, progress)
                    if f < 8:
                        slate = _fade_frame(slate, (f + 1) / 8.0)
                    elif f >= SLATE_FRAMES - SLATE_CROSSFADE:
                        t = (f - (SLATE_FRAMES - SLATE_CROSSFADE) + 1) / float(SLATE_CROSSFADE + 1)
                        slate = _blend_frames(slate, first_game_frame, t)
                    writer.write_silent(slate)

            # Primary 60fps real-time gameplay pass with native SNES stereo audio
            faded_audio = _apply_audio_fades(res.audio_chunks)
            for f in range(clip.num_frames):
                composed = first_game_frame if f == 0 else sidebar.compose(
                    res.frames_rgb[f], res.telemetry[f], f, slowmo=False
                )
                writer.write_live(composed, faded_audio[f])

            # Optional 0.4x slow-mo replay ONLY when clip explicitly marks slowmo_window
            if clip.slowmo_window is not None:
                s0, s1 = clip.slowmo_window
                sm_card = render_slowmo_card(res, s0, s1, sidebar=sidebar, index=idx, total=total)
                first_sm_frame = sidebar.compose(res.frames_rgb[s0], res.telemetry[s0], s0, slowmo=True)
                for f in range(SLOWMO_CARD_FRAMES):
                    if f >= SLOWMO_CARD_FRAMES - 6:
                        t = (f - (SLOWMO_CARD_FRAMES - 6) + 1) / 7.0
                        frame = _blend_frames(sm_card, first_sm_frame, t)
                    else:
                        frame = sm_card
                    writer.write_silent(frame)
                for k_sm, src_f in enumerate(_slowmo_frame_indices(s0, s1)):
                    sm_frame = first_sm_frame if k_sm == 0 else sidebar.compose(
                        res.frames_rgb[src_f], res.telemetry[src_f], src_f, slowmo=True
                    )
                    writer.write_silent(sm_frame)

        if include_outro:
            for f in range(OUTRO_FRAMES):
                if f < 18:
                    frame = _fade_frame(outro_img, (f + 1) / 18.0)
                elif f >= OUTRO_FRAMES - 18:
                    frame = _fade_frame(outro_img, (OUTRO_FRAMES - 1 - f) / 18.0)
                else:
                    frame = outro_img
                writer.write_silent(frame)

        total_video_frames = writer.video_frames

    intro_png = kf_dir / "00_intro_card.png"
    outro_png = kf_dir / "99_outro_card.png"
    Image.fromarray(intro_img).save(intro_png)
    Image.fromarray(outro_img).save(outro_png)

    report = {
        "schema_version": SCHEMA_VERSION,
        "output_mp4": str(out_mp4.resolve()),
        "contact_sheet_png": str(sheet_out.resolve()),
        "intro_card_png": str(intro_png.resolve()),
        "outro_card_png": str(outro_png.resolve()),
        "keyframes": keyframe_paths,
        "canvas": {"width": CANVAS_W, "height": CANVAS_H, "fps": FPS, "gameplay_width": GAME_W, "sidebar_width": SIDE_W},
        "verified_count": len(verified),
        "total_discovered": len(all_results),
        "total_gameplay_frames": sum(r.clip.num_frames for r in verified),
        "total_video_frames": total_video_frames,
        "total_video_duration_sec": round(total_video_frames / FPS, 3),
        "categories": dict(Counter(r.clip.category for r in verified)),
        "ram_writes": 0,
        "opposing_dpad_frames": sum(r.opposing_dpad_frames for r in verified),
        "jargon_warning_count": sum(len(r.jargon_warnings) for r in verified),
        "clips": [r.summary_dict() for r in all_results],
    }
    rep_path = Path(report_path)
    rep_path.parent.mkdir(parents=True, exist_ok=True)
    rep_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _cmd_validate(args: argparse.Namespace) -> int:
    targets = args.targets or [str(CLIPS_DIR)]
    clips: list[ShowcaseClip] = []
    for raw in targets:
        p = Path(raw)
        if p.is_dir():
            clips.extend(discover_clips(p))
        elif p.is_file():
            clips.append(load_clip(p))
        else:
            cand = CLIPS_DIR / f"{raw}.json"
            if cand.is_file():
                clips.append(load_clip(cand))
            else:
                print(f"ERROR: clip or directory not found: {raw}", file=sys.stderr)
                return 2

    if not clips:
        print("No clips found to validate.")
        return 1

    failed = 0
    total_jargon = 0
    with CleanSnes9xReplayer() as replayer:
        for clip in clips:
            res = replayer.replay(clip, capture_frames=False)
            ok = res.passed and (not args.strict_english or not res.jargon_warnings)
            status = "PASS" if ok else "FAIL"
            st = res.start_telemetry
            en = res.end_telemetry
            pos_str = (
                f"0x{st.room_id:04X}({st.x},{st.y}) E{st.hp} -> 0x{en.room_id:04X}({en.x},{en.y}) E{en.hp}"
                if st and en else "n/a"
            )
            print(
                f"[{status}] {clip.slug:<30} {clip.category:<9} {clip.num_frames:4d}f  "
                f"opp={res.opposing_dpad_frames}  goal={clip.goal_label!r}  {pos_str}"
            )
            for w in res.warnings:
                print(f"       WARN  : {w}")
            for jw in res.jargon_warnings:
                total_jargon += 1
                tag = "ERR   " if args.strict_english else "JARGON"
                print(f"       {tag}: {jw}")
            for err in res.errors:
                print(f"       ERR   : {err}")
            if not ok:
                failed += 1
    print(
        f"\nValidated {len(clips) - failed}/{len(clips)} clips cleanly "
        f"(0 RAM writes, real stable-retro snes9x, jargon_warnings={total_jargon})."
    )
    return 0 if failed == 0 else 1


def _cmd_render(args: argparse.Namespace) -> int:
    only = [s.strip() for s in args.only.split(",") if s.strip()] if args.only else None
    out_dir = Path(args.out).resolve().parent
    report = build_showcase(
        clips_dir=Path(args.clips_dir),
        output_mp4=Path(args.out),
        contact_sheet_path=Path(args.contact_sheet) if args.contact_sheet else out_dir / "contact_sheet.png",
        keyframes_dir=Path(args.keyframes_dir) if args.keyframes_dir else out_dir / "keyframes",
        report_path=Path(args.report) if args.report else out_dir / "showcase_report.json",
        only=only,
        min_clips=args.min_clips,
        strict=not args.no_strict,
        strict_english=args.strict_english,
        crf=args.crf,
    )
    print(
        f"Rendered {report['verified_count']} verified clips -> {report['output_mp4']} "
        f"({report['total_video_duration_sec']:.1f}s @ 1280x896 60fps, 0 RAM writes, "
        f"jargon_warnings={report['jargon_warning_count']})"
    )
    print(f"Contact sheet: {report['contact_sheet_png']}")
    print(f"Report       : {args.report or out_dir / 'showcase_report.json'}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m super_metroid.maprando.showcase",
        description="Insane+ 20+ Tricks Showcase validator and compilation renderer.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Replay and verify clips cleanly on real stable-retro snes9x.")
    p_val.add_argument("targets", nargs="*", help="Clip slugs, .json/.npz paths, or directory (default: clips dir)")
    p_val.add_argument("--strict-english", action="store_true", help="Fail validation on raw hex/RAM/node jargon")
    p_val.set_defaults(func=_cmd_validate)

    p_ren = sub.add_parser("render", help="Verify clips and render master MP4 + contact sheet + keyframes.")
    p_ren.add_argument("--clips-dir", default=str(CLIPS_DIR), help="Directory containing <slug>.{npz,json} clips")
    p_ren.add_argument("--out", default=str(DEFAULT_OUTPUT_MP4), help="Output MP4 path")
    p_ren.add_argument("--contact-sheet", default=None, help="Output contact sheet PNG path")
    p_ren.add_argument("--keyframes-dir", default=None, help="Directory for individual keyframe PNGs")
    p_ren.add_argument("--report", default=None, help="Output JSON report path")
    p_ren.add_argument("--only", default="", help="Comma-separated subset of clip slugs to render")
    p_ren.add_argument("--min-clips", type=int, default=1, help="Minimum verified clips required")
    p_ren.add_argument("--no-strict", action="store_true", help="Skip failing clips instead of aborting")
    p_ren.add_argument("--strict-english", action="store_true", help="Reject clips containing raw hex/RAM/node jargon")
    p_ren.add_argument("--crf", type=int, default=DEFAULT_CRF, help="x264 CRF quality (lower=sharper)")
    p_ren.set_defaults(func=_cmd_render)

    args = parser.parse_args(list(argv) if argv is not None else None)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "CANVAS_H",
    "CANVAS_W",
    "CATEGORY_COLORS",
    "CLIPS_DIR",
    "CleanSnes9xReplayer",
    "DEFAULT_CONTACT_SHEET",
    "DEFAULT_OUTPUT_MP4",
    "DEFAULT_REPORT_JSON",
    "FPS",
    "FrameTelemetry",
    "GAME_H",
    "GAME_W",
    "KEYFRAMES_DIR",
    "ReplayResult",
    "SHOWCASE_DIR",
    "SIDE_W",
    "SIDE_X",
    "ShowcaseClip",
    "ShowcaseSidebar",
    "VALID_CATEGORIES",
    "build_showcase",
    "count_opposing_dpad",
    "decode_state_bytes",
    "detect_goal_frame",
    "discover_clips",
    "evaluate_verify_checks",
    "lint_plain_english",
    "load_clip",
    "pose_label",
    "render_contact_sheet",
    "render_intro_card",
    "render_outro_card",
    "render_showcase_frame",
    "render_slowmo_card",
    "render_title_slate",
    "replay_and_verify_clip",
    "sample_telemetry",
    "save_showcase_clip",
]
