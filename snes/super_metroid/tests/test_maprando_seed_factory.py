"""Unit tests for local offline Map Rando seed_factory (no network, no ROM)."""

from __future__ import annotations

import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import threading
from typing import Any

import pytest

from super_metroid.maprando import seed_factory as sf


def _minimal_valid_settings() -> dict[str, Any]:
    return {
        "version": 123,
        "name": "Default",
        "skill_assumption_settings": {"preset": "Basic"},
        "map_layout": "Standard",
    }


def _minimal_spoiler() -> dict[str, Any]:
    return {
        "start_location": {"name": "Ship", "room_id": 8, "node_id": 5, "x": 72.0, "y": 69.5},
        "summary": [
            {
                "step": 1,
                "items": [
                    {"item": "Morph", "location": {"room": "Brinstar Reserve Tank Room"}},
                ],
            }
        ],
        "objectives": ["Kraid", "Phantoon", "Draygon", "Ridley"],
        "game_data": {"rooms": [], "nodes": [], "vertices": [], "links": []},
    }


def _start_fake_maprando_server(
    settings_obj: dict[str, Any],
    spoiler_obj: dict[str, Any],
    *,
    patched_rom_bytes: bytes | None = None,
    tamper_settings: bool = False,
) -> tuple[HTTPServer, str, dict[str, Any]]:
    """Spin up a tiny loopback-only stub matching maprando-web's HTTP contract."""
    state: dict[str, Any] = {"randomize_calls": [], "customize_calls": 0}
    rom_payload = patched_rom_bytes if patched_rom_bytes is not None else (b"\x42" * sf.EXPECTED_ROM_SIZE)

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:
            if self.path == "/":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")
            elif self.path.endswith("/data/settings.json"):
                body = dict(settings_obj)
                if tamper_settings:
                    body["version"] = 999
                raw = json.dumps(body).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            elif self.path.endswith("/data/spoiler.json"):
                raw = json.dumps(spoiler_obj).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            if self.path == "/randomize":
                state["randomize_calls"].append(body.decode("utf-8", errors="replace"))
                idx = len(state["randomize_calls"])
                resp = json.dumps(
                    {
                        "seed_url": f"/seed/LocalStub{idx}/",
                        "seed_hash": f"GEEMER RIPPER ATOMIC POWAMP",
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
            elif self.path.endswith("/customize"):
                state["customize_calls"] += 1
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(rom_payload)))
                self.end_headers()
                self.wfile.write(rom_payload)
            else:
                self.send_response(404)
                self.end_headers()

    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, f"http://127.0.0.1:{port}", state


def test_parse_indices_ranges_and_dedup() -> None:
    assert sf.parse_indices("34-36,35,40") == [34, 35, 36, 40]
    assert sf.parse_indices("42") == [42]
    with pytest.raises(ValueError):
        sf.parse_indices("40-34")
    with pytest.raises(ValueError):
        sf.parse_indices("0")
    with pytest.raises(ValueError):
        sf.parse_indices("")


def test_validate_loopback_url_blocks_remote_maprando() -> None:
    assert sf.validate_loopback_url("http://127.0.0.1:8080/") == "http://127.0.0.1:8080"
    assert sf.validate_loopback_url("http://localhost:9123") == "http://localhost:9123"

    for forbidden in (
        "https://maprando.com/randomize",
        "http://maprando.com:80/randomize",
        "https://127.0.0.1:8080",
        "http://127.0.0.1",
        "http://10.0.0.1:8080",
    ):
        with pytest.raises(ValueError):
            sf.validate_loopback_url(forbidden)


def test_load_basic_settings_validation(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    good.write_text(json.dumps(_minimal_valid_settings()), encoding="utf-8")
    loaded = sf.load_basic_settings(good)
    assert loaded["version"] == 123

    bad_ver = tmp_path / "bad_ver.json"
    s = _minimal_valid_settings()
    s["version"] = 124
    bad_ver.write_text(json.dumps(s), encoding="utf-8")
    with pytest.raises(ValueError, match="version"):
        sf.load_basic_settings(bad_ver)

    bad_preset = tmp_path / "bad_preset.json"
    s2 = _minimal_valid_settings()
    s2["skill_assumption_settings"]["preset"] = "Medium"
    bad_preset.write_text(json.dumps(s2), encoding="utf-8")
    with pytest.raises(ValueError, match="Basic"):
        sf.load_basic_settings(bad_preset)


def test_load_vanilla_rom_checks_sha256(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rom = tmp_path / "vanilla.sfc"
    payload = b"SM_TEST_ROM"
    rom.write_bytes(payload)
    with pytest.raises(ValueError, match="SHA-256"):
        sf.load_vanilla_rom(rom)

    monkeypatch.setattr(sf, "VANILLA_ROM_SHA256", hashlib.sha256(payload).hexdigest())
    assert sf.load_vanilla_rom(rom) == payload


def test_check_local_checkout_validates_required_assets(tmp_path: Path) -> None:
    repo = tmp_path / "MapRandomizer"
    repo.mkdir()
    with pytest.raises(FileNotFoundError, match="maprando-web"):
        sf.check_local_checkout(repo)

    bin_path = repo / "rust" / "target" / "release" / "maprando-web"
    bin_path.parent.mkdir(parents=True)
    bin_path.write_bytes(b"#!/bin/sh\n")
    bin_path.chmod(0o755)

    with pytest.raises(FileNotFoundError, match="missing offline assets"):
        sf.check_local_checkout(repo)

    for rel in sf._REQUIRED_CHECKOUT_SUBPATHS:
        p = repo / rel
        if rel.endswith(".json"):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("{}", encoding="utf-8")
        else:
            p.mkdir(parents=True, exist_ok=True)

    assert sf.check_local_checkout(repo) == bin_path.resolve()


def test_mint_seed_from_server_writes_files_and_manifest_schema(tmp_path: Path) -> None:
    settings = _minimal_valid_settings()
    spoiler = _minimal_spoiler()
    httpd, url, state = _start_fake_maprando_server(settings, spoiler)
    try:
        out_dir = tmp_path / "roms" / "maprando"
        entry = sf.mint_seed_from_server(
            url,
            idx=34,
            random_seed=1034,
            settings_obj=settings,
            vanilla_rom=b"\x00" * 16,
            out_dir=out_dir,
            repo_root=tmp_path,
            split="holdout_local",
        )
        assert entry["idx"] == 34
        assert entry["random_seed"] == "1034"
        assert entry["seed_url"] == "local://v123b/seed/LocalStub1/"
        assert entry["seed_hash"] == "GEEMER RIPPER ATOMIC POWAMP"
        assert entry["rom_path"] == "roms/maprando/seed_34/maprando_basic_seed34.sfc"
        assert entry["rom_size"] == sf.EXPECTED_ROM_SIZE
        assert entry["start_location"] == spoiler["start_location"]
        assert entry["step1_items"] == [["Morph", "Brinstar Reserve Tank Room"]]
        assert entry["split"] == "holdout_local"

        rom_file = out_dir / "seed_34" / "maprando_basic_seed34.sfc"
        spoiler_file = out_dir / "seed_34" / "spoiler.json"
        assert rom_file.is_file()
        assert rom_file.stat().st_size == sf.EXPECTED_ROM_SIZE
        assert json.loads(spoiler_file.read_text(encoding="utf-8")) == spoiler
        assert len(state["randomize_calls"]) == 1
        assert state["customize_calls"] == 1
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_mint_seed_rejects_settings_mismatch_and_bad_rom_size(tmp_path: Path) -> None:
    settings = _minimal_valid_settings()
    spoiler = _minimal_spoiler()

    httpd1, url1, _ = _start_fake_maprando_server(settings, spoiler, tamper_settings=True)
    try:
        with pytest.raises(RuntimeError, match="settings.json mismatch"):
            sf.mint_seed_from_server(
                url1,
                idx=34,
                random_seed=1034,
                settings_obj=settings,
                vanilla_rom=b"abc",
                out_dir=tmp_path,
                repo_root=tmp_path,
            )
    finally:
        httpd1.shutdown()
        httpd1.server_close()

    httpd2, url2, _ = _start_fake_maprando_server(settings, spoiler, patched_rom_bytes=b"short")
    try:
        with pytest.raises(RuntimeError, match="patched ROM size"):
            sf.mint_seed_from_server(
                url2,
                idx=34,
                random_seed=1034,
                settings_obj=settings,
                vanilla_rom=b"abc",
                out_dir=tmp_path,
                repo_root=tmp_path,
            )
    finally:
        httpd2.shutdown()
        httpd2.server_close()


def test_cli_mint_blind_redacts_step1_and_updates_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = _minimal_valid_settings()
    spoiler = _minimal_spoiler()
    settings_path = tmp_path / "basic_v123_settings.json"
    settings_path.write_text(json.dumps(settings), encoding="utf-8")
    vanilla_path = tmp_path / "SuperMetroid.sfc"
    vanilla_bytes = b"VANILLA_STUB"
    vanilla_path.write_bytes(vanilla_bytes)
    monkeypatch.setattr(sf, "VANILLA_ROM_SHA256", hashlib.sha256(vanilla_bytes).hexdigest())

    out_dir = tmp_path / "roms" / "maprando"
    manifest_path = out_dir / "manifest.json"
    out_dir.mkdir(parents=True)
    sf.save_manifest([{"idx": 33, "random_seed": "1033", "rom_path": "roms/maprando/seed_33/maprando_basic_seed33.sfc"}], manifest_path)

    httpd, url, state = _start_fake_maprando_server(settings, spoiler)
    try:
        rc = sf.main(
            [
                "--indices",
                "34-35",
                "--out-dir",
                str(out_dir),
                "--manifest",
                str(manifest_path),
                "--settings",
                str(settings_path),
                "--vanilla-rom",
                str(vanilla_path),
                "--server-url",
                url,
                "--split",
                "holdout_local",
                "--blind",
            ]
        )
        assert rc == 0
        stdout = capsys.readouterr().out
        assert "<blind>" in stdout
        assert "Brinstar Reserve Tank Room" not in stdout
        assert "Morph" not in stdout

        entries = sf.load_manifest(manifest_path)
        assert [e["idx"] for e in entries] == [33, 34, 35]
        assert entries[1]["split"] == "holdout_local"
        assert entries[2]["random_seed"] == "1035"
        assert len(state["randomize_calls"]) == 2

        # Re-running without --force skips already-minted seeds cleanly.
        rc2 = sf.main(
            [
                "--indices",
                "34-35",
                "--out-dir",
                str(out_dir),
                "--manifest",
                str(manifest_path),
                "--settings",
                str(settings_path),
                "--vanilla-rom",
                str(vanilla_path),
                "--server-url",
                url,
                "--blind",
            ]
        )
        assert rc2 == 0
        assert len(state["randomize_calls"]) == 2
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_cli_refuses_overwriting_existing_1_to_33_without_force(capsys: pytest.CaptureFixture[str]) -> None:
    rc = sf.main(["--indices", "33"])
    assert rc == 2
    assert "Seeds 1-33" in capsys.readouterr().err


def test_cli_dry_run_does_not_touch_server(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = sf.main(["--indices", "34-35", "--out-dir", str(tmp_path), "--no-manifest", "--dry-run"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "[dry-run] seed_34" in out
    assert "[dry-run] seed_35" in out


def test_bench_discovers_seeds_minted_by_seed_factory_and_json_blind_redacts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from super_metroid.maprando import bench

    settings = _minimal_valid_settings()
    spoiler = _minimal_spoiler()
    settings_path = tmp_path / "basic_v123_settings.json"
    settings_path.write_text(json.dumps(settings), encoding="utf-8")
    vanilla_path = tmp_path / "SuperMetroid.sfc"
    vanilla_bytes = b"VANILLA_BENCH_STUB"
    vanilla_path.write_bytes(vanilla_bytes)
    monkeypatch.setattr(sf, "VANILLA_ROM_SHA256", hashlib.sha256(vanilla_bytes).hexdigest())

    out_dir = tmp_path / "roms" / "maprando"
    manifest_path = out_dir / "manifest.json"

    httpd, url, _ = _start_fake_maprando_server(settings, spoiler)
    try:
        rc = sf.main(
            [
                "--indices",
                "34-35",
                "--out-dir",
                str(out_dir),
                "--manifest",
                str(manifest_path),
                "--settings",
                str(settings_path),
                "--vanilla-rom",
                str(vanilla_path),
                "--server-url",
                url,
                "--split",
                "holdout_local",
                "--blind",
                "--json",
            ]
        )
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["indices"] == [34, 35]
        assert all("step1_items" not in entry for entry in payload["minted"])

        targets = bench.discover_seeds(manifest_path=manifest_path, seed_spec="34-35")
        assert [t.seed_id for t in targets] == ["seed_34", "seed_35"]
        assert [t.idx for t in targets] == [34, 35]
        assert all(t.rom_path.is_file() for t in targets)
        assert all(t.spoiler_path is not None and t.spoiler_path.is_file() for t in targets)
        assert all(t.seed_hash == "GEEMER RIPPER ATOMIC POWAMP" for t in targets)
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_cli_mint_hard_preset_writes_hard_rom_and_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = _minimal_valid_settings()
    settings["name"] = "Custom"
    settings["skill_assumption_settings"]["preset"] = "Hard"
    spoiler = _minimal_spoiler()
    settings_path = tmp_path / "hard_v123_settings.json"
    settings_path.write_text(json.dumps(settings), encoding="utf-8")
    vanilla_path = tmp_path / "SuperMetroid.sfc"
    vanilla_bytes = b"VANILLA_HARD_STUB"
    vanilla_path.write_bytes(vanilla_bytes)
    monkeypatch.setattr(sf, "VANILLA_ROM_SHA256", hashlib.sha256(vanilla_bytes).hexdigest())

    out_dir = tmp_path / "roms" / "maprando_hard"
    manifest_path = out_dir / "manifest.json"

    httpd, url, _ = _start_fake_maprando_server(settings, spoiler)
    try:
        # Hard preset allows minting seed 1 without hitting Basic's Seeds 1-33 overwrite guard.
        rc = sf.main(
            [
                "--preset",
                "Hard",
                "--indices",
                "1,11",
                "--out-dir",
                str(out_dir),
                "--manifest",
                str(manifest_path),
                "--settings",
                str(settings_path),
                "--vanilla-rom",
                str(vanilla_path),
                "--server-url",
                url,
                "--blind",
            ]
        )
        assert rc == 0
        out = capsys.readouterr().out
        assert "<blind>" in out
        entries = sf.load_manifest(manifest_path)
        assert [e["idx"] for e in entries] == [1, 11]
        assert all(e.get("preset") == "Hard" for e in entries)
        assert entries[0]["split"] == "dev_hard"
        assert entries[1]["split"] == "holdout_hard"
        assert entries[0]["rom_path"].endswith("maprando_hard_seed1.sfc")
        assert (out_dir / "seed_1" / "maprando_hard_seed1.sfc").is_file()
        assert (out_dir / "seed_11" / "maprando_hard_seed11.sfc").is_file()
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.rom
def test_rom_local_seed_factory_mints_and_verifies_temp_seed(tmp_path: Path) -> None:
    if not sf.DEFAULT_MAPRANDO_BIN.is_file() or not sf.DEFAULT_VANILLA_ROM_PATH.is_file():
        pytest.skip("Local MapRandomizer release binary or vanilla ROM not present")
    entries = sf.mint_seeds(
        [998],
        seed_base=1000,
        out_dir=tmp_path,
        manifest_path=None,
        force=True,
    )
    assert len(entries) == 1
    entry = entries[0]
    assert entry["rom_size"] == sf.EXPECTED_ROM_SIZE
    assert entry["seed_url"].startswith("local://v123b/seed/")
    rom_path = tmp_path / "seed_998" / "maprando_basic_seed998.sfc"
    spoiler_path = tmp_path / "seed_998" / "spoiler.json"
    vr = sf.verify_seed_isolated(rom_path, spoiler_path, blind=True)
    assert vr.boot_ok, f"ROM boot check failed: {vr}"
    assert vr.boot_game_state == 8
    assert vr.boot_room_id == 0x91F8
    assert vr.boot_health == 99
    assert vr.spoiler_ok, f"SpoilerGuide check failed: {vr}"
    assert vr.credits is True
    assert vr.objectives_ok is True

