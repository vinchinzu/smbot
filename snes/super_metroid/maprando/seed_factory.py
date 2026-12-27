"""Local offline Map Randomizer seed factory (Basic v123 preset).

Mints fresh Super Metroid Map Randomizer seeds using a local build of upstream
``blkerby/MapRandomizer`` (``maprando-web`` bound strictly to ``127.0.0.1`` with
``--seed-repository-url mem`` and local ``v119-*-avro`` map pools + Mosaic
patches). Never contacts ``maprando.com`` or any remote server.

Usage::

    # Mint 10 blind local holdout seeds (seed_34..43) and verify boot + SpoilerGuide
    uv run python -m super_metroid.maprando.seed_factory \\
        --indices 34-43 --split holdout_local --blind --verify

    # Dry-run plan without spawning the local server
    uv run python -m super_metroid.maprando.seed_factory --indices 34-43 --dry-run

    # Verify already-minted seeds (ROM boot to Zebes gs=8 + offline SpoilerGuide)
    uv run python -m super_metroid.maprando.seed_factory --indices 34-43 --blind --verify-only
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from typing import Any, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
import urllib.request
import uuid

from super_metroid.paths import GAME_DIR, REPO_DIR, SHARED_ROM

DEFAULT_MAPRANDO_REPO: Path = GAME_DIR / "refs" / "MapRandomizer"
DEFAULT_MAPRANDO_BIN: Path = DEFAULT_MAPRANDO_REPO / "rust" / "target" / "release" / "maprando-web"
DEFAULT_OUTPUT_DIR: Path = REPO_DIR / "roms" / "maprando"
DEFAULT_MANIFEST_PATH: Path = DEFAULT_OUTPUT_DIR / "manifest.json"
DEFAULT_SETTINGS_PATH: Path = DEFAULT_OUTPUT_DIR / "basic_v123_settings.json"
DEFAULT_VANILLA_ROM_PATH: Path = SHARED_ROM

VANILLA_ROM_SHA256 = "12b77c4bc9c1832cee8881244659065ee1d84c70c3d29e6eaf92e6798cc2ca72"
EXPECTED_ROM_SIZE = 4_194_304
EXPECTED_SETTINGS_VERSION = 123
EXPECTED_PRESET_NAME = "Default"
EXPECTED_SKILL_PRESET = "Basic"

_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})

# Exact customization fields matching roms/maprando/mint_basic_seeds.py and
# Seeds 1-33 (verified byte-for-byte SHA256 parity on patched .sfc ROMs).
CUSTOMIZE_FIELDS: tuple[tuple[str, str], ...] = (
    ("samus_sprite", "samus_vanilla"),
    ("etank_color", "de3894"),
    ("energy_tank_color", ""),
    ("room_theming", "tiling"),
    ("door_theme", "vanilla"),
    ("music", "area"),
    ("shaking", "Reduced"),
    ("flashing", "Reduced"),
    ("disable_beeping", "false"),
    ("room_palettes", "vanilla"),
    ("tile_theme", "area_themed"),
    ("reserve_hud_style", "true"),
    ("vanilla_screw_attack_animation", "false"),
    ("room_names", "true"),
    ("map_theme", "Light"),
    ("item_dot_change", "Fade"),
    ("transition_letters", "true"),
    ("boss_icons", "true"),
    ("miniboss_icons", "true"),
    ("save_icons", "true"),
    ("statues_hallway_tiling", "Default"),
    ("statues_hallway_audio", "Enabled"),
    ("control_shot", "X"),
    ("control_jump", "A"),
    ("control_dash", "B"),
    ("control_item_select", "Select"),
    ("control_item_cancel", "Y"),
    ("control_angle_up", "R"),
    ("control_angle_down", "L"),
    ("quick_reload_l", "on"),
    ("quick_reload_r", "on"),
    ("quick_reload_select", "on"),
    ("quick_reload_start", "on"),
    ("spin_lock_x", "on"),
    ("spin_lock_l", "on"),
    ("spin_lock_r", "on"),
    ("spin_lock_up", "on"),
    ("save_state_x", "on"),
    ("save_state_l", "on"),
    ("save_state_r", "on"),
    ("save_state_select", "on"),
    ("load_state_y", "on"),
    ("load_state_l", "on"),
    ("load_state_r", "on"),
    ("load_state_select", "on"),
    ("moonwalk", "false"),
)

_REQUIRED_CHECKOUT_SUBPATHS: tuple[str, ...] = (
    "rust/data/presets",
    "rust/data/tech_data.json",
    "rust/data/notable_data.json",
    "maps/vanilla",
    "maps/v119-small-avro",
    "maps/v119-standard-avro",
    "maps/v119-wild-avro",
    "patches/mosaic",
    "MapRandoSprites/samus_sprites/manifest.json",
)


@dataclass(frozen=True)
class SeedVerifyResult:
    """Result of verifying a minted Map Rando seed (boot + offline SpoilerGuide)."""

    rom_path: str
    spoiler_path: str
    boot_ok: bool
    boot_frames: int
    boot_game_state: int
    boot_room_id: int
    boot_health: int
    spoiler_ok: bool
    credits: bool
    objectives_ok: bool
    goals: int
    steps: int
    rooms: int
    items_count: int
    bosses_count: int
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "rom_path": self.rom_path,
            "spoiler_path": self.spoiler_path,
            "boot_ok": self.boot_ok,
            "boot_frames": self.boot_frames,
            "boot_game_state": self.boot_game_state,
            "boot_room_id": f"0x{self.boot_room_id:04X}",
            "boot_health": self.boot_health,
            "spoiler_ok": self.spoiler_ok,
            "credits": self.credits,
            "objectives_ok": self.objectives_ok,
            "goals": self.goals,
            "steps": self.steps,
            "rooms": self.rooms,
            "items_count": self.items_count,
            "bosses_count": self.bosses_count,
            "error": self.error,
        }


# ---------------------------------------------------------------------------
# Parsing, validation, and strict local-only guards
# ---------------------------------------------------------------------------


def parse_indices(spec: str) -> list[int]:
    """Parse comma-separated seed indices and inclusive ranges (e.g. ``'34-43'``)."""
    out: list[int] = []
    for raw_part in spec.split(","):
        part = raw_part.strip()
        if not part:
            continue
        if "-" in part:
            lo_s, hi_s = part.split("-", 1)
            lo, hi = int(lo_s.strip()), int(hi_s.strip())
            if lo <= 0 or hi < lo:
                raise ValueError(f"Invalid seed index range: {part!r}")
            out.extend(range(lo, hi + 1))
        else:
            idx = int(part)
            if idx <= 0:
                raise ValueError(f"Seed index must be positive, got {idx}")
            out.append(idx)
    if not out:
        raise ValueError(f"No seed indices parsed from {spec!r}")
    return sorted(set(out))


def split_label(idx: int) -> str:
    """Default dataset split label for a seed index."""
    if idx <= 5:
        return "dev"
    if idx <= 10:
        return "check"
    if idx <= 20:
        return "eval"
    if idx <= 25:
        return "holdout_m4"
    if idx <= 30:
        return "holdout_m5"
    if idx <= 33:
        return "holdout_m6"
    return "holdout_local"


def validate_loopback_url(url: str) -> str:
    """Validate that ``url`` targets strictly a local loopback HTTP server.

    Refuses any non-loopback host (including ``maprando.com``) so local seed
    generation can never accidentally hit remote servers.
    """
    parsed = urlparse(url)
    if parsed.scheme != "http":
        raise ValueError(f"Local seed factory only allows http:// loopback URLs, got {url!r}")
    host = (parsed.hostname or "").lower()
    if host not in _LOOPBACK_HOSTS:
        raise ValueError(
            f"Refusing non-loopback seed server {url!r}; host must be one of {sorted(_LOOPBACK_HOSTS)}"
        )
    if parsed.port is None:
        raise ValueError(f"Local seed server URL must include an explicit port, got {url!r}")
    return url.rstrip("/")


def load_basic_settings(path: Path = DEFAULT_SETTINGS_PATH) -> dict[str, Any]:
    """Load and validate the local Basic v123 settings JSON (never downloads)."""
    settings_path = Path(path)
    if not settings_path.is_file():
        raise FileNotFoundError(f"Basic v123 settings file not found: {settings_path}")
    data = json.loads(settings_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {settings_path}")
    if data.get("version") != EXPECTED_SETTINGS_VERSION:
        raise ValueError(
            f"Expected settings version {EXPECTED_SETTINGS_VERSION}, got {data.get('version')!r}"
        )
    if data.get("name") != EXPECTED_PRESET_NAME:
        raise ValueError(
            f"Expected preset name {EXPECTED_PRESET_NAME!r}, got {data.get('name')!r}"
        )
    skill_preset = (data.get("skill_assumption_settings") or {}).get("preset")
    if skill_preset != EXPECTED_SKILL_PRESET:
        raise ValueError(
            f"Expected skill_assumption_settings.preset={EXPECTED_SKILL_PRESET!r}, got {skill_preset!r}"
        )
    return data


def load_vanilla_rom(path: Path = DEFAULT_VANILLA_ROM_PATH) -> bytes:
    """Read the vanilla unheadered Super Metroid ROM and verify its SHA-256."""
    rom_path = Path(path)
    if not rom_path.is_file():
        raise FileNotFoundError(f"Vanilla ROM not found: {rom_path}")
    data = rom_path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != VANILLA_ROM_SHA256:
        raise ValueError(
            f"Vanilla ROM SHA-256 mismatch at {rom_path}: {digest} != {VANILLA_ROM_SHA256}"
        )
    return data


def check_local_checkout(
    repo_dir: Path = DEFAULT_MAPRANDO_REPO,
    *,
    binary: Path | None = None,
) -> Path:
    """Verify the local MapRandomizer checkout, release binary, and offline data."""
    repo = Path(repo_dir).resolve()
    if not repo.is_dir():
        raise FileNotFoundError(
            f"Local MapRandomizer checkout not found at {repo}. "
            "Clone blkerby/MapRandomizer tag v123b with submodules and download v119 map pools + Mosaic."
        )
    bin_path = (
        Path(binary).resolve()
        if binary is not None
        else Path(os.environ.get("MAPRANDO_WEB_BIN") or (repo / "rust" / "target" / "release" / "maprando-web")).resolve()
    )
    if not bin_path.is_file() or not os.access(bin_path, os.X_OK):
        raise FileNotFoundError(
            f"Built maprando-web binary not found/executable at {bin_path}. "
            f"Build with: cd {repo / 'rust'} && CARGO_BUILD_JOBS=6 cargo build --release -j 6 --bin maprando-web"
        )
    missing = [sub for sub in _REQUIRED_CHECKOUT_SUBPATHS if not (repo / sub).exists()]
    if missing:
        raise FileNotFoundError(
            f"Local MapRandomizer checkout at {repo} is missing offline assets: {missing}"
        )
    return bin_path


# ---------------------------------------------------------------------------
# Local loopback HTTP helpers & server lifecycle
# ---------------------------------------------------------------------------


def _build_direct_opener() -> urllib.request.OpenerDirector:
    """Return an opener that bypasses any environment HTTP_PROXY for loopback."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _http_get(url: str, *, timeout_s: float = 60.0) -> bytes:
    validate_loopback_url(url)
    opener = _build_direct_opener()
    req = urllib.request.Request(url, method="GET")
    with opener.open(req, timeout=timeout_s) as resp:
        if resp.status != 200:
            raise RuntimeError(f"GET {url} returned HTTP {resp.status}")
        return resp.read()


def _multipart_post(
    url: str,
    fields: Sequence[tuple[str, str]],
    *,
    file_field: tuple[str, str, bytes] | None = None,
    timeout_s: float = 90.0,
) -> bytes:
    validate_loopback_url(url)
    boundary = "----LocalMapRandoSeedFactory" + uuid.uuid4().hex
    parts: list[bytes] = []
    for k, v in fields:
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode(
                "utf-8"
            )
        )
    if file_field is not None:
        fname, filename, content = file_field
        parts.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{fname}"; '
                f'filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'
            ).encode("utf-8")
            + content
            + b"\r\n"
        )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    req = urllib.request.Request(
        url,
        data=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    opener = _build_direct_opener()
    with opener.open(req, timeout=timeout_s) as resp:
        if resp.status != 200:
            raise RuntimeError(f"POST {url} returned HTTP {resp.status}")
        return resp.read()


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class LocalMapRandoServer:
    """Context manager running local ``maprando-web --seed-repository-url mem``."""

    def __init__(
        self,
        repo_dir: Path = DEFAULT_MAPRANDO_REPO,
        *,
        binary: Path | None = None,
        port: int | None = None,
        startup_timeout_s: float = 60.0,
    ) -> None:
        self.repo_dir = Path(repo_dir).resolve()
        self.binary = check_local_checkout(self.repo_dir, binary=binary)
        self.port = int(port) if port is not None else _pick_free_port()
        self.startup_timeout_s = float(startup_timeout_s)
        self.url = f"http://127.0.0.1:{self.port}"
        self._proc: subprocess.Popen[bytes] | None = None
        self._log_file: Any = None
        self._log_path: Path | None = None

    def _read_log_tail(self, max_chars: int = 2000) -> str:
        if self._log_path is None or not self._log_path.is_file():
            return ""
        text = self._log_path.read_text(encoding="utf-8", errors="replace")
        return text[-max_chars:]

    def start(self) -> str:
        if self._proc is not None:
            return self.url
        fd, raw_path = tempfile.mkstemp(prefix="maprando_web_", suffix=".log")
        self._log_path = Path(raw_path)
        self._log_file = os.fdopen(fd, "wb")
        env = dict(os.environ)
        env.setdefault("RUST_LOG", "warn")
        env["NO_PROXY"] = "127.0.0.1,localhost"
        cmd = [
            str(self.binary),
            "--seed-repository-url",
            "mem",
            "--port",
            str(self.port),
        ]
        self._proc = subprocess.Popen(
            cmd,
            cwd=str(self.repo_dir / "rust"),
            stdout=self._log_file,
            stderr=subprocess.STDOUT,
            env=env,
        )
        deadline = time.monotonic() + self.startup_timeout_s
        opener = _build_direct_opener()
        while time.monotonic() < deadline:
            rc = self._proc.poll()
            if rc is not None:
                tail = self._read_log_tail()
                self.stop()
                raise RuntimeError(
                    f"Local maprando-web exited early (rc={rc}) before becoming ready:\n{tail}"
                )
            try:
                with opener.open(f"{self.url}/", timeout=2.0) as resp:
                    if resp.status == 200:
                        return self.url
            except (URLError, HTTPError, OSError):
                time.sleep(0.2)
        tail = self._read_log_tail()
        self.stop()
        raise TimeoutError(
            f"Local maprando-web did not become ready on {self.url} within {self.startup_timeout_s:.1f}s:\n{tail}"
        )

    def stop(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5.0)
        if self._log_file is not None:
            try:
                self._log_file.close()
            finally:
                self._log_file = None
        if self._log_path is not None:
            try:
                self._log_path.unlink(missing_ok=True)
            finally:
                self._log_path = None

    def __enter__(self) -> LocalMapRandoServer:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


# ---------------------------------------------------------------------------
# Seed minting & manifest management
# ---------------------------------------------------------------------------


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


def _format_rom_path(rom_path: Path, *, repo_root: Path) -> str:
    resolved = rom_path.resolve()
    try:
        return resolved.relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return str(resolved)


def _extract_step1_items(spoiler: Mapping[str, Any]) -> list[list[str]]:
    summary = spoiler.get("summary")
    if not isinstance(summary, list) or not summary:
        return []
    first = summary[0]
    if not isinstance(first, Mapping):
        return []
    items = first.get("items") or []
    return [
        [str(it["item"]), str(it["location"]["room"])]
        for it in items
        if isinstance(it, Mapping) and "item" in it and isinstance(it.get("location"), Mapping)
    ]


def mint_seed_from_server(
    server_url: str,
    *,
    idx: int,
    random_seed: int,
    settings_obj: Mapping[str, Any],
    vanilla_rom: bytes,
    out_dir: Path = DEFAULT_OUTPUT_DIR,
    repo_root: Path = REPO_DIR,
    split: str | None = None,
    generator_tag: str = "v123b",
    timeout_s: float = 90.0,
) -> dict[str, Any]:
    """Mint one Basic v123 seed from a local ``maprando-web`` instance.

    Writes ``seed_{idx}/maprando_basic_seed{idx}.sfc`` and
    ``seed_{idx}/spoiler.json`` under ``out_dir`` and returns a manifest entry
    matching the schema of ``roms/maprando/manifest.json`` (Seeds 1-33).
    """
    base_url = validate_loopback_url(server_url)

    # 1. POST /randomize
    raw_resp = _multipart_post(
        f"{base_url}/randomize",
        [
            ("spoiler_token", ""),
            ("settings", json.dumps(settings_obj)),
            ("random_seed", str(random_seed)),
        ],
        timeout_s=timeout_s,
    )
    resp = json.loads(raw_resp)
    seed_rel = str(resp["seed_url"])
    if not seed_rel.startswith("/"):
        seed_rel = "/" + seed_rel
    if not seed_rel.endswith("/"):
        seed_rel += "/"
    seed_hash = str(resp["seed_hash"])
    local_seed_http = base_url + seed_rel

    # 2. Verify echoed settings.json matches Basic v123 exactly
    got_settings = json.loads(_http_get(local_seed_http + "data/settings.json", timeout_s=30.0))
    if got_settings != settings_obj:
        raise RuntimeError(
            f"Seed {idx} (rs={random_seed}) settings.json mismatch against Basic v123 template"
        )

    # 3. Fetch spoiler.json
    spoiler_bytes = _http_get(local_seed_http + "data/spoiler.json", timeout_s=60.0)
    spoiler = json.loads(spoiler_bytes)
    if not isinstance(spoiler, dict) or "game_data" not in spoiler or "start_location" not in spoiler:
        raise RuntimeError(f"Seed {idx} spoiler.json missing required top-level keys")

    # 4. Customize ROM using vanilla SuperMetroid.sfc
    patched_rom = _multipart_post(
        local_seed_http + "customize",
        CUSTOMIZE_FIELDS,
        file_field=("rom", "SuperMetroid.sfc", vanilla_rom),
        timeout_s=timeout_s,
    )
    if len(patched_rom) != EXPECTED_ROM_SIZE:
        raise RuntimeError(
            f"Seed {idx} patched ROM size {len(patched_rom)} != expected {EXPECTED_ROM_SIZE}"
        )

    seed_dir = Path(out_dir) / f"seed_{idx}"
    rom_path = seed_dir / f"maprando_basic_seed{idx}.sfc"
    spoiler_path = seed_dir / "spoiler.json"
    _atomic_write_bytes(spoiler_path, spoiler_bytes)
    _atomic_write_bytes(rom_path, patched_rom)

    entry: dict[str, Any] = {
        "idx": int(idx),
        "random_seed": str(random_seed),
        "seed_url": f"local://{generator_tag}{seed_rel}",
        "seed_hash": seed_hash,
        "rom_path": _format_rom_path(rom_path, repo_root=repo_root),
        "rom_size": len(patched_rom),
        "start_location": spoiler["start_location"],
        "step1_items": _extract_step1_items(spoiler),
    }
    if split:
        entry["split"] = split
    return entry


def load_manifest(manifest_path: Path = DEFAULT_MANIFEST_PATH) -> list[dict[str, Any]]:
    path = Path(manifest_path)
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON list in manifest {path}")
    return data


def save_manifest(entries: Sequence[Mapping[str, Any]], manifest_path: Path = DEFAULT_MANIFEST_PATH) -> None:
    ordered = sorted((dict(e) for e in entries), key=lambda e: int(e["idx"]))
    _atomic_write_text(Path(manifest_path), json.dumps(ordered, indent=2) + "\n")


def mint_seeds(
    indices: Sequence[int],
    *,
    seed_base: int = 1000,
    out_dir: Path = DEFAULT_OUTPUT_DIR,
    manifest_path: Path | None = DEFAULT_MANIFEST_PATH,
    settings_path: Path = DEFAULT_SETTINGS_PATH,
    vanilla_rom_path: Path = DEFAULT_VANILLA_ROM_PATH,
    repo_dir: Path = DEFAULT_MAPRANDO_REPO,
    binary: Path | None = None,
    server_url: str | None = None,
    split: str | None = None,
    force: bool = False,
    repo_root: Path = REPO_DIR,
) -> list[dict[str, Any]]:
    """Mint a batch of seeds locally and optionally persist them to ``manifest_path``."""
    settings_obj = load_basic_settings(settings_path)
    vanilla_rom = load_vanilla_rom(vanilla_rom_path)

    manifest_entries = load_manifest(manifest_path) if manifest_path is not None else []
    by_idx: dict[int, dict[str, Any]] = {int(e["idx"]): dict(e) for e in manifest_entries}

    to_mint: list[int] = []
    results: dict[int, dict[str, Any]] = {}
    for idx in indices:
        seed_dir = Path(out_dir) / f"seed_{idx}"
        rom_path = seed_dir / f"maprando_basic_seed{idx}.sfc"
        spoiler_path = seed_dir / "spoiler.json"
        if not force and rom_path.is_file() and spoiler_path.is_file() and idx in by_idx:
            results[idx] = by_idx[idx]
        else:
            to_mint.append(idx)

    if to_mint:
        if server_url is not None:
            validated_url = validate_loopback_url(server_url)
            for idx in to_mint:
                entry = mint_seed_from_server(
                    validated_url,
                    idx=idx,
                    random_seed=seed_base + idx,
                    settings_obj=settings_obj,
                    vanilla_rom=vanilla_rom,
                    out_dir=out_dir,
                    repo_root=repo_root,
                    split=split or split_label(idx),
                )
                results[idx] = entry
                by_idx[idx] = entry
                if manifest_path is not None:
                    save_manifest(list(by_idx.values()), manifest_path)
        else:
            with LocalMapRandoServer(repo_dir=repo_dir, binary=binary) as srv:
                for idx in to_mint:
                    entry = mint_seed_from_server(
                        srv.url,
                        idx=idx,
                        random_seed=seed_base + idx,
                        settings_obj=settings_obj,
                        vanilla_rom=vanilla_rom,
                        out_dir=out_dir,
                        repo_root=repo_root,
                        split=split or split_label(idx),
                    )
                    results[idx] = entry
                    by_idx[idx] = entry
                    if manifest_path is not None:
                        save_manifest(list(by_idx.values()), manifest_path)

    return [results[idx] for idx in indices]


# ---------------------------------------------------------------------------
# Verification: real ROM power-on boot (gs=8) + offline SpoilerGuide credits
# ---------------------------------------------------------------------------


def verify_rom_boot(rom_path: Path | str, *, max_frames: int = 1800) -> dict[str, Any]:
    """Boot a Map Rando ROM from power-on to Zebes gameplay (``gs=8``)."""
    from super_metroid import ram
    from super_metroid.dev.common import make_maprando_env
    from super_metroid.maprando.runner import boot_maprando_to_landing_site

    resolved = Path(rom_path).resolve()
    env = make_maprando_env(resolved, skip_dsp=True)
    try:
        frames = boot_maprando_to_landing_site(env, max_frames=max_frames)
        st = ram.parse_env_state(env, frame=frames)
        boot_ok = (
            st.game_state == ram.GS_ORDINARY
            and st.room_id != 0
            and st.door_transition == 0
            and st.health > 0
        )
        return {
            "boot_ok": bool(boot_ok),
            "boot_frames": int(frames),
            "boot_game_state": int(st.game_state),
            "boot_room_id": int(st.room_id),
            "boot_health": int(st.health),
        }
    finally:
        env.close()


def verify_spoiler_offline(
    spoiler_path: Path | str,
    *,
    logic: Any | None = None,
    max_goals: int = 200,
    blind: bool = False,
) -> dict[str, Any]:
    """Run offline ``SpoilerGuide`` simulation to Credits without touching live ROM."""
    from super_metroid.maprando import combat_adapter
    from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex
    from super_metroid.maprando.spoiler_guide import SpoilerGuide
    from super_metroid.maprando.world import (
        BlindWorldGraph,
        FLAG_MARIDIA_TUBE_BROKEN,
        FLAG_MOTHER_BRAIN,
        ROOM_LANDING_SITE,
        ROOM_MOTHER_BRAIN,
        SHIP_NODE_ID,
    )

    idx_logic = logic if logic is not None else RoomLogicIndex.load_default()
    guide = SpoilerGuide.from_file(Path(spoiler_path), idx_logic)
    world = BlindWorldGraph(idx_logic)
    guide.seed_world(world)

    inv = InventorySnapshot(
        items=frozenset(),
        flags=frozenset({"f_TourianOpen"}),
        energy=99,
        max_energy=99,
    )
    cur_room, cur_node = ROOM_LANDING_SITE, SHIP_NODE_ID
    escape_active = False
    visited_rooms = {cur_room}
    items_got: list[str] = []
    bosses_got: list[str] = []
    steps_taken = 0
    credits = False
    goals_taken = 0

    for g in range(max_goals):
        ready = combat_adapter.ready_boss_rooms(inv, inv.flags)
        plan = guide.choose_next_goal(
            world,
            cur_room,
            cur_node,
            inv,
            boss_ready_rooms=ready,
            escape_active=escape_active,
        )
        if plan is None:
            goals_taken = g
            break
        steps_taken += len(plan.steps)
        for st in plan.steps:
            visited_rooms.add(st.room_id)
            if st.kind == "cross_door":
                world.opened_doors.add((st.room_id, st.from_node))
                if st.target_room is not None and st.target_node is not None:
                    cur_room, cur_node = st.target_room, st.target_node
                    world._last_room_entry[cur_room] = cur_node
                    visited_rooms.add(cur_room)
                    peer = world.door_links.get((st.room_id, st.from_node))
                    if peer == (cur_room, cur_node) and world.door_links.get(peer) == (
                        st.room_id,
                        st.from_node,
                    ):
                        world.opened_doors.add(peer)
            elif st.kind == "intra_item":
                cur_room, cur_node = st.room_id, st.to_node
                item_name = guide.item_locations.get((cur_room, cur_node), "Nothing")
                world.observe_item_collected(cur_room, cur_node, item_name)
                if item_name != "Nothing":
                    inv = inv.with_item(item_name)
                    items_got.append(item_name)
            elif st.kind == "intra_refill":
                cur_room, cur_node = st.room_id, st.to_node
                world.observe_refill_used(cur_room, cur_node)
                inv = InventorySnapshot(
                    items=inv.items,
                    flags=inv.flags,
                    energy=inv.max_energy,
                    max_energy=inv.max_energy,
                    reserve_energy=inv.reserve_energy,
                    missiles=inv.max_missiles,
                    max_missiles=inv.max_missiles,
                    supers=inv.max_supers,
                    max_supers=inv.max_supers,
                    power_bombs=inv.max_power_bombs,
                    max_power_bombs=inv.max_power_bombs,
                )
            elif st.kind == "break_tube":
                cur_room, cur_node = st.room_id, st.to_node
                inv = inv.with_flag(FLAG_MARIDIA_TUBE_BROKEN)
            elif st.kind == "boss":
                cur_room, cur_node = st.room_id, st.to_node
                info = combat_adapter.BOSS_ROOM_MAP.get(cur_room)
                if info is not None:
                    inv = inv.with_flag(info.flag_name)
                    bosses_got.append(info.flag_name)
                if cur_room == ROOM_MOTHER_BRAIN:
                    inv = inv.with_flag(FLAG_MOTHER_BRAIN)
                    escape_active = True
            elif st.kind == "escape_ship":
                credits = True
                goals_taken = g + 1
                break
            else:
                cur_room, cur_node = st.room_id, st.to_node
        if credits:
            break
    else:
        goals_taken = max_goals

    boss_set = set(bosses_got)
    objectives_ok = (
        bool(guide.objectives)
        and all(obj in boss_set for obj in guide.objectives)
        and FLAG_MOTHER_BRAIN in boss_set
    )
    out: dict[str, Any] = {
        "spoiler_ok": bool(credits and objectives_ok),
        "credits": bool(credits),
        "objectives_ok": bool(objectives_ok),
        "goals": int(goals_taken),
        "steps": int(steps_taken),
        "rooms": int(len(visited_rooms)),
        "items_count": int(len(items_got)),
        "bosses_count": int(len(bosses_got)),
    }
    if not blind and not credits:
        out["stalled_at"] = [f"0x{cur_room:04X}", int(cur_node)]
    return out


_SUBPROCESS_VERIFY_SNIPPET = """
import json, sys
from pathlib import Path
from super_metroid.maprando.seed_factory import verify_rom_boot, verify_spoiler_offline

rom_path = Path(sys.argv[1])
spoiler_path = Path(sys.argv[2])
blind = sys.argv[3] == "1"
boot = verify_rom_boot(rom_path)
sp = verify_spoiler_offline(spoiler_path, blind=blind)
print(json.dumps({"boot": boot, "spoiler": sp}))
"""


def verify_seed_isolated(
    rom_path: Path | str,
    spoiler_path: Path | str,
    *,
    blind: bool = False,
    timeout_s: float = 120.0,
) -> SeedVerifyResult:
    """Verify ROM boot (``gs=8``) and ``SpoilerGuide`` in an isolated subprocess.

    Subprocess isolation guarantees one ROM per ``fastcore`` process and forces
    headless SDL/Qt env vars.
    """
    rom = Path(rom_path).resolve()
    spoiler = Path(spoiler_path).resolve()
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["SDL_VIDEODRIVER"] = "dummy"
    env["SDL_AUDIODRIVER"] = "dummy"
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                _SUBPROCESS_VERIFY_SNIPPET,
                str(rom),
                str(spoiler),
                "1" if blind else "0",
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return SeedVerifyResult(
            rom_path=str(rom),
            spoiler_path=str(spoiler),
            boot_ok=False,
            boot_frames=0,
            boot_game_state=0,
            boot_room_id=0,
            boot_health=0,
            spoiler_ok=False,
            credits=False,
            objectives_ok=False,
            goals=0,
            steps=0,
            rooms=0,
            items_count=0,
            bosses_count=0,
            error=f"verification timed out after {timeout_s:.1f}s",
        )
    if proc.returncode != 0:
        err_tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
        return SeedVerifyResult(
            rom_path=str(rom),
            spoiler_path=str(spoiler),
            boot_ok=False,
            boot_frames=0,
            boot_game_state=0,
            boot_room_id=0,
            boot_health=0,
            spoiler_ok=False,
            credits=False,
            objectives_ok=False,
            goals=0,
            steps=0,
            rooms=0,
            items_count=0,
            bosses_count=0,
            error=" | ".join(err_tail) or f"subprocess exited rc={proc.returncode}",
        )
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    boot = payload["boot"]
    sp = payload["spoiler"]
    return SeedVerifyResult(
        rom_path=str(rom),
        spoiler_path=str(spoiler),
        boot_ok=bool(boot["boot_ok"]),
        boot_frames=int(boot["boot_frames"]),
        boot_game_state=int(boot["boot_game_state"]),
        boot_room_id=int(boot["boot_room_id"]),
        boot_health=int(boot["boot_health"]),
        spoiler_ok=bool(sp["spoiler_ok"]),
        credits=bool(sp["credits"]),
        objectives_ok=bool(sp["objectives_ok"]),
        goals=int(sp["goals"]),
        steps=int(sp["steps"]),
        rooms=int(sp["rooms"]),
        items_count=int(sp["items_count"]),
        bosses_count=int(sp["bosses_count"]),
    )


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------


def _format_entry_line(entry: Mapping[str, Any], *, blind: bool) -> str:
    split = entry.get("split") or split_label(int(entry["idx"]))
    step1_str = "<blind>" if blind else str(entry.get("step1_items", []))
    return (
        f"[ok] seed_{entry['idx']} ({split}) rs={entry['random_seed']} "
        f"url={entry['seed_url']} hash={entry['seed_hash']!r} step1={step1_str}"
    )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Mint local offline Super Metroid Map Rando Basic (v123) seeds."
    )
    parser.add_argument(
        "--indices",
        required=True,
        help="Seed indices or inclusive ranges to mint/verify, e.g. '34-43' or '34,35'",
    )
    parser.add_argument(
        "--seed-base",
        type=int,
        default=1000,
        help="random_seed = seed_base + idx (default: 1000, matching Seeds 1-33)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Output root directory for seed_N folders (default: {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST_PATH,
        help=f"Manifest JSON path to update (default: {DEFAULT_MANIFEST_PATH})",
    )
    parser.add_argument(
        "--no-manifest",
        action="store_true",
        help="Do not read or update manifest.json (useful for temp-dir parity checks)",
    )
    parser.add_argument(
        "--settings",
        type=Path,
        default=DEFAULT_SETTINGS_PATH,
        help=f"Basic v123 settings template JSON (default: {DEFAULT_SETTINGS_PATH})",
    )
    parser.add_argument(
        "--vanilla-rom",
        type=Path,
        default=DEFAULT_VANILLA_ROM_PATH,
        help=f"Vanilla SuperMetroid.sfc path (default: {DEFAULT_VANILLA_ROM_PATH})",
    )
    parser.add_argument(
        "--maprando-repo",
        type=Path,
        default=DEFAULT_MAPRANDO_REPO,
        help=f"Local blkerby/MapRandomizer checkout (default: {DEFAULT_MAPRANDO_REPO})",
    )
    parser.add_argument(
        "--binary",
        type=Path,
        default=None,
        help="Explicit path to built maprando-web binary",
    )
    parser.add_argument(
        "--server-url",
        default=None,
        help="Reuse an already-running local loopback maprando-web URL (e.g. http://127.0.0.1:8080)",
    )
    parser.add_argument(
        "--split",
        default=None,
        help="Dataset split label stored in manifest.json (default: derived from index)",
    )
    parser.add_argument(
        "--blind",
        action="store_true",
        help="Suppress step1_items and spoiler details from stdout for zero-exposure holdouts",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-mint seeds even if files and manifest entries already exist",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print plan without spawning maprando-web or writing files",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify each seed boots to Zebes (gs=8) and clears offline SpoilerGuide",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Skip minting; only verify existing seed_N ROM + spoiler files",
    )
    parser.add_argument(
        "--verify-jobs",
        type=int,
        default=4,
        help="Max parallel verification subprocesses (default: 4)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit final summary as JSON",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    indices = parse_indices(args.indices)
    if not args.verify_only and not args.dry_run and any(i <= 33 for i in indices) and not args.force:
        print(
            "Refusing to overwrite existing Seeds 1-33 without --force.",
            file=sys.stderr,
        )
        return 2

    manifest_path: Path | None = None if args.no_manifest else args.manifest

    if args.dry_run:
        existing = (
            {int(e["idx"]) for e in load_manifest(manifest_path)}
            if manifest_path is not None
            else set()
        )
        for idx in indices:
            rs = args.seed_base + idx
            print(
                f"[dry-run] seed_{idx} ({args.split or split_label(idx)}) "
                f"rs={rs} out={args.out_dir / f'seed_{idx}'} in_manifest={idx in existing}"
            )
        return 0

    minted: list[dict[str, Any]] = []
    if not args.verify_only:
        minted = mint_seeds(
            indices,
            seed_base=args.seed_base,
            out_dir=args.out_dir,
            manifest_path=manifest_path,
            settings_path=args.settings,
            vanilla_rom_path=args.vanilla_rom,
            repo_dir=args.maprando_repo,
            binary=args.binary,
            server_url=args.server_url,
            split=args.split,
            force=args.force,
        )
        if not args.json:
            for entry in minted:
                print(_format_entry_line(entry, blind=args.blind), flush=True)

    verify_results: list[SeedVerifyResult] = []
    if args.verify or args.verify_only:
        pairs = [
            (
                args.out_dir / f"seed_{idx}" / f"maprando_basic_seed{idx}.sfc",
                args.out_dir / f"seed_{idx}" / "spoiler.json",
            )
            for idx in indices
        ]
        workers = max(1, min(6, int(args.verify_jobs), len(pairs)))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            verify_results = list(
                ex.map(
                    lambda pair: verify_seed_isolated(pair[0], pair[1], blind=args.blind),
                    pairs,
                )
            )
        if not args.json:
            for idx, vr in zip(indices, verify_results):
                status = "PASS" if (vr.boot_ok and vr.spoiler_ok) else "FAIL"
                print(
                    f"[verify:{status}] seed_{idx} boot={vr.boot_ok} "
                    f"(frames={vr.boot_frames} gs={vr.boot_game_state} room=0x{vr.boot_room_id:04X} hp={vr.boot_health}) "
                    f"spoiler={vr.spoiler_ok} (credits={vr.credits} goals={vr.goals} steps={vr.steps} "
                    f"rooms={vr.rooms} items={vr.items_count} bosses={vr.bosses_count})"
                    + (f" err={vr.error}" if vr.error else ""),
                    flush=True,
                )

    all_verified = all(vr.boot_ok and vr.spoiler_ok for vr in verify_results)
    if args.json:
        summary_entries = [
            {k: v for k, v in e.items() if not (args.blind and k == "step1_items")}
            for e in minted
        ]
        print(
            json.dumps(
                {
                    "indices": indices,
                    "minted": summary_entries,
                    "verified": [vr.to_dict() for vr in verify_results],
                    "all_verified": all_verified,
                },
                indent=2,
            )
        )
    return 0 if all_verified else 1


if __name__ == "__main__":
    raise SystemExit(main())
