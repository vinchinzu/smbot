"""Unit tests for the multi-core registry, state envelopes, FPS parsing, and core discovery."""

from __future__ import annotations

import zipfile
from fractions import Fraction
from pathlib import Path

import pytest

from retro_harness.cores import (
    NTSC_SNES_FPS,
    PAL_SNES_FPS,
    CoreSpec,
    core_ids,
    detect_state_backend,
    get_core,
    raw_state_size,
    register_core,
    resolve_movie_backend,
    tag_state,
    unwrap_state,
)
from retro_harness.libretro import core_extension, find_libretro_core, find_libsnes_core
from retro_harness.video import VideoCaptureConfig, parse_fps


def test_state_envelope_roundtrip_and_legacy_magic() -> None:
    raw = b"\x01\x02\x03\x04payload"
    tagged = tag_state("mesen_s", raw)
    assert detect_state_backend(tagged) == "mesen_s"
    ident, out = unwrap_state(tagged)
    assert ident == "mesen_s"
    assert out == raw
    assert raw_state_size(tagged) == len(raw)

    # Legacy untagged states stay backward-compatible.
    assert detect_state_backend(b"PK\x03\x04lsnes-zip") == "lsnes"
    assert detect_state_backend(b"#!s9xsnp:0001") == "snes9x"
    assert detect_state_backend(b"BST1xxxx") == "bsnes"
    assert detect_state_backend(b"MSSxxxx") == "mesen_s"
    assert detect_state_backend(b"unknown-bytes") == "snes9x"


def test_register_custom_community_core() -> None:
    spec = CoreSpec(
        id="community_test_core",
        display_name="Community Test SNES Core",
        kind="libretro",
        core_names=("community_test",),
        boot_idle_frames=0,
        native_fps=PAL_SNES_FPS,
        movie_core_aliases=("community-emu",),
    )
    register_core(spec, replace=True)
    assert "community_test_core" in core_ids()
    assert get_core("community_test_core") is spec
    assert get_core("community_test_core").env_var == "RETRO_CORE_COMMUNITY_TEST_CORE"


def test_unknown_backend_fails_closed() -> None:
    with pytest.raises(ValueError, match="unknown emulator backend"):
        get_core("nonexistent_core_xyz")


def test_parse_fps_supports_rational_float_and_int() -> None:
    val, spec = parse_fps(NTSC_SNES_FPS)
    assert pytest.approx(val, rel=1e-9) == 60.098811862348406
    assert spec == f"{NTSC_SNES_FPS.numerator}/{NTSC_SNES_FPS.denominator}"

    val_s, spec_s = parse_fps("21477272/357366")
    assert val_s == val
    assert spec_s == spec

    val_i, spec_i = parse_fps(60)
    assert val_i == 60.0
    assert spec_i == "60"

    cfg = VideoCaptureConfig(fps=NTSC_SNES_FPS)
    assert pytest.approx(cfg.to_dict()["fps"], rel=1e-6) == 60.098814

    with pytest.raises(ValueError, match="positive"):
        parse_fps(0)
    with pytest.raises(ValueError, match="positive"):
        parse_fps(Fraction(-1, 60))


def test_resolve_movie_backend_headers(tmp_path: Path) -> None:
    lsmv = tmp_path / "run.lsmv"
    with zipfile.ZipFile(lsmv, "w") as zf:
        zf.writestr("coreversion", "bsnes v085 (Compatibility core)\n")
        zf.writestr("input", "F.|............\n")
    assert resolve_movie_backend(lsmv) == "bsnes_v085"
    assert resolve_movie_backend(lsmv, prefer_in_process=False) == "lsnes"

    bk2_v115 = tmp_path / "v115.bk2"
    with zipfile.ZipFile(bk2_v115, "w") as zf:
        zf.writestr("Header.txt", "Platform SNES\nCore BSNESv115+\n")
    assert resolve_movie_backend(bk2_v115) == "bsnes"

    bk2_compat = tmp_path / "compat.bk2"
    with zipfile.ZipFile(bk2_compat, "w") as zf:
        zf.writestr("Header.txt", "Platform SNES\nCore BSNES\n")
        zf.writestr("SyncSettings.json", '{"o":{"$type":"BizHawk.Emulation.Cores.Nintendo.SNES.LibsnesCore+SnesSyncSettings"}}\n')
    assert resolve_movie_backend(bk2_compat) == "bsnes_v085"

    bk2_s9x = tmp_path / "s9x.bk2"
    with zipfile.ZipFile(bk2_s9x, "w") as zf:
        zf.writestr("Header.txt", "Platform SNES\nCore Snes9x\n")
    assert resolve_movie_backend(bk2_s9x) == "snes9x_libretro"

    smv = tmp_path / "old.smv"
    smv.write_bytes(b"SMV\x1a")
    assert resolve_movie_backend(smv) == "snes9x"


def test_find_libsnes_core_env_priority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = tmp_path / f"libsnes{core_extension()}"
    fake.write_bytes(b"stub")
    monkeypatch.setenv("RETRO_CORE_BSNES_V085", str(fake))
    assert find_libsnes_core() == fake.resolve()


def test_find_libretro_core_env_and_dir_priority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ext = core_extension()
    fake_core = tmp_path / f"mycore_libretro{ext}"
    fake_core.write_bytes(b"stub")

    monkeypatch.setenv("RETRO_CORES_DIR", str(tmp_path))
    monkeypatch.delenv("RETRO_LIBRETRO_CORE", raising=False)
    monkeypatch.delenv("SMEDIT_LIBRETRO_CORE", raising=False)
    assert find_libretro_core(("mycore",), include_smedit=False) == fake_core.resolve()

    explicit = tmp_path / f"explicit_libretro{ext}"
    explicit.write_bytes(b"stub")
    monkeypatch.setenv("SMEDIT_LIBRETRO_CORE", str(explicit))
    assert find_libretro_core(("mycore",), include_smedit=True) == explicit.resolve()
    assert find_libretro_core(("mycore",), include_smedit=False) == fake_core.resolve()


def test_find_smedit_core_reads_smedit_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from retro_harness.libretro import find_smedit_core

    fake_home = tmp_path / "home"
    smedit_dir = fake_home / ".smedit"
    smedit_dir.mkdir(parents=True)
    configured = tmp_path / f"custom_smedit{core_extension()}"
    configured.write_bytes(b"stub")
    (smedit_dir / "config.json").write_text(
        f'{{"libretroCorePath": "{configured}"}}\n', encoding="utf-8"
    )
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.delenv("RETRO_CORE_SMEDIT_SNES9X", raising=False)
    monkeypatch.delenv("SMEDIT_LIBRETRO_CORE", raising=False)
    assert find_smedit_core() == configured.resolve()


def test_state_slots_unwraps_rhst_envelope() -> None:
    from retro_harness.fastcore import StateSlots

    raw = b"\xAA" * 64
    tagged = tag_state("mesen_s", raw)
    slots = StateSlots.create(raw_state_size(tagged), 2)
    try:
        idx = slots.put(0, tagged)
        assert idx == 0
        assert bytes(slots.mm[:64]) == raw
    finally:
        slots.close()
