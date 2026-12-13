#!/usr/bin/env python3
"""Build the Super Norfair ROM hack into repo ``roms/`` and wire its integration.

Patches vanilla ``roms/SuperMetroid.sfc`` (NTSC, unheadered, 3 MiB,
SHA1 da957f0d…) with Kenny Cason's (Kentroid's) Super Norfair v1.1 IPS patch
from https://github.com/kennycason/super_metroid_editor.

Outputs (gitignored under ``roms/``):
- ``roms/patches/Super_Norfair-v1.1.ips``
- ``roms/SuperMetroid_SuperNorfair.sfc``

Integration:
- ``snes/super_metroid/custom_integrations/SuperMetroid-SuperNorfair-Snes/``

```bash
uv run python snes/super_metroid/scripts/setup_super_norfair_rom.py
uv run python snes/super_metroid/scripts/setup_super_norfair_rom.py --status
```
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import urllib.request
from pathlib import Path

from super_metroid.paths import (
    PRACTICE_INTEGRATION_DIR,
    REPO_DIR,
    SHARED_ROM,
    SUPER_NORFAIR_INTEGRATION_DIR,
    SUPER_NORFAIR_ROM,
    VANILLA_ROM_SHA1,
)
from super_metroid.scripts.setup_practice_rom import apply_ips

IPS_URL = (
    "https://raw.githubusercontent.com/kennycason/super_metroid_editor/main/"
    "projects/Super%20Norfair/Super%20Norfair-v1.1.ips"
)
IPS_FILENAME = "Super_Norfair-v1.1.ips"
EXPECTED_ROM_SIZE = 3_145_728
EXPECTED_SN_SHA1 = "9ec74495819dd474f61481af55d3196433cd531c"


def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_integration() -> Path:
    """Create ``custom_integrations/SuperMetroid-SuperNorfair-Snes`` if needed."""
    SUPER_NORFAIR_INTEGRATION_DIR.mkdir(parents=True, exist_ok=True)
    for name in ("data.json", "metadata.json", "scenario.json"):
        dst = SUPER_NORFAIR_INTEGRATION_DIR / name
        if not dst.exists():
            shutil.copy2(PRACTICE_INTEGRATION_DIR / name, dst)
    rom_link = SUPER_NORFAIR_INTEGRATION_DIR / "rom.sfc"
    target = Path("../../../../roms/SuperMetroid_SuperNorfair.sfc")
    if not rom_link.is_symlink() or rom_link.readlink() != target:
        if rom_link.exists() or rom_link.is_symlink():
            rom_link.unlink()
        rom_link.symlink_to(target)
    return SUPER_NORFAIR_INTEGRATION_DIR


def build_super_norfair_rom(*, cache_dir: Path | None = None, force: bool = False) -> Path:
    if not SHARED_ROM.is_file():
        raise FileNotFoundError(
            f"vanilla ROM missing: {SHARED_ROM}\n"
            "Place NTSC Super Metroid (unheadered .sfc) at roms/SuperMetroid.sfc"
        )
    vanilla_sha = _sha1(SHARED_ROM)
    if vanilla_sha.lower() != VANILLA_ROM_SHA1.lower():
        print(f"warning: vanilla SHA1 {vanilla_sha} != expected {VANILLA_ROM_SHA1}")

    cache = cache_dir or (REPO_DIR / "roms" / "patches")
    cache.mkdir(parents=True, exist_ok=True)
    ips_path = cache / IPS_FILENAME
    if force or not ips_path.is_file():
        print(f"download {IPS_URL}")
        urllib.request.urlretrieve(IPS_URL, ips_path)

    if SUPER_NORFAIR_ROM.is_file() and not force:
        cur_sha = _sha1(SUPER_NORFAIR_ROM)
        if cur_sha.lower() == EXPECTED_SN_SHA1:
            print(f"ready: {SUPER_NORFAIR_ROM} sha1={cur_sha}")
            ensure_integration()
            return SUPER_NORFAIR_ROM

    patched = apply_ips(SHARED_ROM.read_bytes(), ips_path.read_bytes())
    SUPER_NORFAIR_ROM.write_bytes(patched)
    sha = _sha1(SUPER_NORFAIR_ROM)
    print(f"wrote {SUPER_NORFAIR_ROM} ({len(patched)} bytes) sha1={sha}")
    ensure_integration()
    return SUPER_NORFAIR_ROM


def status() -> int:
    rows = [
        ("vanilla", SHARED_ROM, VANILLA_ROM_SHA1),
        ("super_norfair v1.1", SUPER_NORFAIR_ROM, EXPECTED_SN_SHA1),
    ]
    ok = True
    for name, path, expect in rows:
        if not path.is_file():
            print(f"MISSING  {name}: {path}")
            ok = False
            continue
        sha = _sha1(path)
        size = path.stat().st_size
        mismatch = expect and sha.lower() != expect.lower()
        if mismatch:
            ok = False
        extra = f" expected={expect}" if mismatch else ""
        print(f"OK       {name}: {path} size={size} sha1={sha}{extra}")
    link = SUPER_NORFAIR_INTEGRATION_DIR / "rom.sfc"
    print(f"INTEG    {SUPER_NORFAIR_INTEGRATION_DIR} rom.sfc={'OK' if link.exists() else 'MISSING'}")
    return 0 if ok and link.exists() else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--status", action="store_true", help="print ROM presence + hashes")
    p.add_argument("--force", action="store_true", help="re-download IPS and rebuild")
    args = p.parse_args(argv)
    if args.status:
        return status()
    build_super_norfair_rom(force=args.force)
    return status()


if __name__ == "__main__":
    raise SystemExit(main())
