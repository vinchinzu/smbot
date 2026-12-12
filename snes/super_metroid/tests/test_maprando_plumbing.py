"""Tests for Map Rando emulator plumbing, RAM/clipdata readers, and PLM classifiers."""

from __future__ import annotations

import json
import pickle
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from retro_harness import fastcore
from super_metroid.dev import common
from super_metroid.plm import (
    ADDR_PLM_BLOCK,
    ADDR_PLM_ID,
    ADDR_PLM_INST,
    ADDR_PLM_ROOM_ARG,
    ADDR_ROOM_WIDTH,
    DOOR_PLM_TABLE,
    ITEM_PLM_TABLE,
    DoorPlm,
    ItemPlm,
    classify_door_plm,
    classify_item_plm,
    door_plms,
    item_plms,
    snapshot_plms,
)
from super_metroid.ram import (
    ADDR_BTS_DATA,
    ADDR_COLLECTED_BEAMS,
    ADDR_COLLECTED_ITEMS,
    ADDR_DOOR_BITS,
    ADDR_ITEM_BITS,
    ADDR_LEVEL_DATA,
    ADDR_ROOM_HEIGHT,
    BOMBS_MASK,
    CHARGE_BEAM_MASK,
    GRAPPLE_MASK,
    GRAVITY_MASK,
    HI_JUMP_MASK,
    ICE_BEAM_MASK,
    MORPH_BALL_MASK,
    PLASMA_BEAM_MASK,
    SCREW_ATTACK_MASK,
    SNES_WRAM_BANK,
    SPACE_JUMP_MASK,
    SPAZER_BEAM_MASK,
    SPEED_BOOSTER_MASK,
    SPRING_BALL_MASK,
    VARIA_MASK,
    WAVE_BEAM_MASK,
    XRAY_MASK,
    RoomClipdata,
    is_door_bit_set,
    is_item_bit_set,
    parse_state,
    read_door_bits,
    read_item_bits,
    read_room_clipdata,
    read_room_clipdata_from_wram,
)


def _put_u16(buf: np.ndarray, addr: int, val: int) -> None:
    buf[addr] = val & 0xFF
    buf[addr + 1] = (val >> 8) & 0xFF


def test_item_and_beam_masks_and_properties() -> None:
    ram = np.zeros(0x2000, dtype=np.uint8)
    item_cases = [
        (VARIA_MASK, "varia", "has_varia"),
        (SPRING_BALL_MASK, "spring_ball", "has_spring_ball"),
        (MORPH_BALL_MASK, "morph_ball", "has_morph_ball"),
        (SCREW_ATTACK_MASK, "screw_attack", "has_screw_attack"),
        (GRAVITY_MASK, "gravity", "has_gravity"),
        (HI_JUMP_MASK, "hi_jump", "has_hi_jump"),
        (SPACE_JUMP_MASK, "space_jump", "has_space_jump"),
        (BOMBS_MASK, "bombs", "has_bombs"),
        (SPEED_BOOSTER_MASK, "speed_booster", "has_speed_booster"),
        (GRAPPLE_MASK, "grapple", "has_grapple"),
        (XRAY_MASK, "xray", "has_xray"),
    ]
    for mask, short_name, has_name in item_cases:
        ram.fill(0)
        _put_u16(ram, ADDR_COLLECTED_ITEMS, mask)
        st = parse_state(ram)
        assert getattr(st, short_name) is True
        assert getattr(st, has_name) is True
        for other_mask, other_short, other_has in item_cases:
            if other_mask != mask:
                assert getattr(st, other_short) is False
                assert getattr(st, other_has) is False

    beam_cases = [
        (WAVE_BEAM_MASK, "wave_beam", "has_wave_beam"),
        (ICE_BEAM_MASK, "ice_beam", "has_ice_beam"),
        (SPAZER_BEAM_MASK, "spazer_beam", "has_spazer_beam"),
        (PLASMA_BEAM_MASK, "plasma_beam", "has_plasma_beam"),
        (CHARGE_BEAM_MASK, "charge_beam", "has_charge_beam"),
    ]
    for mask, short_name, has_name in beam_cases:
        ram.fill(0)
        _put_u16(ram, ADDR_COLLECTED_BEAMS, mask)
        st = parse_state(ram)
        assert getattr(st, short_name) is True
        assert getattr(st, has_name) is True
        for other_mask, other_short, other_has in beam_cases:
            if other_mask != mask:
                assert getattr(st, other_short) is False
                assert getattr(st, other_has) is False


def test_clipdata_and_bitfield_readers() -> None:
    wram = np.zeros(0x20000, dtype=np.uint8)
    w, h = 4, 3
    _put_u16(wram, ADDR_ROOM_WIDTH, w)
    _put_u16(wram, ADDR_ROOM_HEIGHT, h)

    expected_clip = np.array(
        [
            [0x8, 0x0, 0x9, 0xC],
            [0x1, 0x0, 0x0, 0x8],
            [0x8, 0xF, 0xB, 0x8],
        ],
        dtype=np.uint8,
    )
    expected_bts = np.array(
        [
            [0x00, 0x00, 0x02, 0x45],
            [0x13, 0x00, 0x00, 0x00],
            [0x00, 0x07, 0x01, 0x00],
        ],
        dtype=np.uint8,
    )
    for y in range(h):
        for x in range(w):
            idx = y * w + x
            word = (int(expected_clip[y, x]) << 12) | (0x0123 + idx)
            _put_u16(wram, ADDR_LEVEL_DATA + 2 * idx, word)
            wram[ADDR_BTS_DATA + idx] = expected_bts[y, x]

    cd = read_room_clipdata_from_wram(wram)
    assert isinstance(cd, RoomClipdata)
    assert (cd.width, cd.height) == (w, h)
    assert cd.clip.dtype == np.uint8
    assert cd.bts.dtype == np.uint8
    assert np.array_equal(cd.clip, expected_clip)
    assert np.array_equal(cd.bts, expected_bts)

    # Mutating source WRAM must not mutate returned arrays.
    wram[ADDR_LEVEL_DATA + 1] = 0x00
    wram[ADDR_BTS_DATA] = 0xFF
    assert cd.clip[0, 0] == 0x8
    assert cd.bts[0, 0] == 0x00

    # read_room_clipdata works via env.wram AND via env.data.memory.blocks[0x7E0000].
    wram[ADDR_LEVEL_DATA + 1] = 0x81
    wram[ADDR_BTS_DATA] = 0x00
    fake_fast_env = SimpleNamespace(wram=memoryview(wram))
    cd_fast = read_room_clipdata(fake_fast_env)
    assert np.array_equal(cd_fast.clip, expected_clip)

    fake_retro_env = SimpleNamespace(
        data=SimpleNamespace(memory=SimpleNamespace(blocks={SNES_WRAM_BANK: wram.tobytes()}))
    )
    cd_retro = read_room_clipdata(fake_retro_env)
    assert np.array_equal(cd_retro.clip, expected_clip)
    assert np.array_equal(cd_retro.bts, expected_bts)

    # Item & door bitfields.
    wram[ADDR_ITEM_BITS + (0x2A >> 3)] |= 1 << (0x2A & 7)
    wram[ADDR_DOOR_BITS + (0x57 >> 3)] |= 1 << (0x57 & 7)
    ibits = read_item_bits(wram)
    dbits = read_door_bits(fake_fast_env)
    assert len(ibits) == 32
    assert len(dbits) == 32
    assert is_item_bit_set(ibits, 0x2A) is True
    assert is_item_bit_set(ibits, 0x2B) is False
    assert is_item_bit_set(ibits, -1) is False
    assert is_item_bit_set(ibits, 256) is False
    assert is_door_bit_set(dbits, 0x57) is True
    assert is_door_bit_set(dbits, 0x56) is False

    # 0x0 room returns empty arrays without crashing.
    zero_wram = np.zeros(0x20000, dtype=np.uint8)
    empty_cd = read_room_clipdata_from_wram(zero_wram)
    assert empty_cd.clip.shape == (0, 0)
    assert empty_cd.bts.shape == (0, 0)

    # Short buffer raises ValueError.
    with pytest.raises(ValueError):
        read_room_clipdata_from_wram(wram[:0x2000])
    with pytest.raises(ValueError):
        read_item_bits(wram[:0x2000])
    with pytest.raises(ValueError):
        read_door_bits(wram[:0x2000])


def test_door_and_item_plm_classifiers_and_extractors() -> None:
    # Spot check every door family.
    assert classify_door_plm(0xC842) == ("gray", "left", "gray")
    assert classify_door_plm(0xC848) == ("gray", "right", "gray")
    assert classify_door_plm(0xC84E) == ("gray", "up", "gray")
    assert classify_door_plm(0xC854) == ("gray", "down", "gray")
    assert classify_door_plm(0xBAF4) == ("gray", "right", "gray")
    assert classify_door_plm(0xFA00) == ("gray", "left", "gray")
    assert classify_door_plm(0xFA06) == ("gray", "down", "gray")
    assert classify_door_plm(0xFA0C) == ("gray", "up", "gray")

    assert classify_door_plm(0xC85A) == ("yellow", "left", "power_bomb")
    assert classify_door_plm(0xC860) == ("yellow", "right", "power_bomb")
    assert classify_door_plm(0xC866) == ("yellow", "up", "power_bomb")
    assert classify_door_plm(0xC86C) == ("yellow", "down", "power_bomb")

    assert classify_door_plm(0xC872) == ("green", "left", "super")
    assert classify_door_plm(0xC878) == ("green", "right", "super")
    assert classify_door_plm(0xC87E) == ("green", "up", "super")
    assert classify_door_plm(0xC884) == ("green", "down", "super")

    assert classify_door_plm(0xC88A) == ("red", "left", "missile")
    assert classify_door_plm(0xC890) == ("red", "right", "missile")
    assert classify_door_plm(0xC896) == ("red", "up", "missile")
    assert classify_door_plm(0xC89C) == ("red", "down", "missile")

    assert classify_door_plm(0xC8BA) == ("blue", "left", "closing")
    assert classify_door_plm(0xC8BE) == ("blue", "right", "closing")
    assert classify_door_plm(0xC8C2) == ("blue", "up", "closing")
    assert classify_door_plm(0xC8C6) == ("blue", "down", "closing")

    assert classify_door_plm(0xDB48) == ("gadora", "right", "gadora")
    assert classify_door_plm(0xDB4C) == ("gadora", "right", "gadora")
    assert classify_door_plm(0xDB56) == ("gadora", "left", "gadora")

    assert classify_door_plm(0xFCC0) == ("beam", "left", "beam")
    assert classify_door_plm(0xFCC6) == ("beam", "right", "beam")
    assert classify_door_plm(0xFCCC) == ("beam", "up", "beam")
    assert classify_door_plm(0xFCD2) == ("beam", "down", "beam")
    assert classify_door_plm(0xB703) is None

    # All 21 item families × 3 variants + Nothing.
    assert len(ITEM_PLM_TABLE) == 21 * 3 + 1
    assert classify_item_plm(0xEED7) == ("energy_tank", "visible")
    assert classify_item_plm(0xEEDB) == ("missile", "visible")
    assert classify_item_plm(0xEEDF) == ("super_missile", "visible")
    assert classify_item_plm(0xEEE3) == ("power_bomb", "visible")
    assert classify_item_plm(0xEF07) == ("varia_suit", "visible")
    assert classify_item_plm(0xEF23) == ("morph_ball", "visible")
    assert classify_item_plm(0xEF27) == ("reserve_tank", "visible")
    assert classify_item_plm(0xEF2B) == ("energy_tank", "chozo")
    assert classify_item_plm(0xEF6F) == ("space_jump", "chozo")
    assert classify_item_plm(0xEF7F) == ("energy_tank", "hidden")
    assert classify_item_plm(0xEFCF) == ("reserve_tank", "hidden")
    assert classify_item_plm(0xF700) == ("nothing", "visible")
    assert classify_item_plm(0xC85A) is None

    # No overlap between door and item tables.
    assert not (set(DOOR_PLM_TABLE) & set(ITEM_PLM_TABLE))

    # Synthetic RAM snapshot -> door_plms / item_plms + arg field.
    ram = np.zeros(0x2000, dtype=np.uint8)
    _put_u16(ram, ADDR_ROOM_WIDTH, 32)
    # Slot 0: Yellow door facing left at (30, 6), arg=0x0057
    _put_u16(ram, ADDR_PLM_ID + 0, 0xC85A)
    _put_u16(ram, ADDR_PLM_BLOCK + 0, (6 * 32 + 30) * 2)
    _put_u16(ram, ADDR_PLM_INST + 0, 0xC024)
    _put_u16(ram, ADDR_PLM_ROOM_ARG + 0, 0x0057)
    # Slot 1: Varia Suit visible at (14, 9), arg=0x0004
    _put_u16(ram, ADDR_PLM_ID + 2, 0xEF07)
    _put_u16(ram, ADDR_PLM_BLOCK + 2, (9 * 32 + 14) * 2)
    _put_u16(ram, ADDR_PLM_INST + 2, 0xE2BB)
    _put_u16(ram, ADDR_PLM_ROOM_ARG + 2, 0x0004)
    # Slot 2: Non-door/non-item PLM
    _put_u16(ram, ADDR_PLM_ID + 4, 0xB703)
    _put_u16(ram, ADDR_PLM_BLOCK + 4, (2 * 32 + 3) * 2)

    snaps = snapshot_plms(ram)
    assert len(snaps) == 3
    assert snaps[0]["arg"] == 0x0057
    assert snaps[1]["arg"] == 0x0004

    doors = door_plms(ram)
    assert doors == (
        DoorPlm(
            slot=0,
            plm_id=0xC85A,
            color="yellow",
            direction="left",
            lock_kind="power_bomb",
            bx=30,
            by=6,
            px=30 * 16 + 8,
            py=6 * 16 + 8,
            inst=0xC024,
            arg=0x0057,
        ),
    )

    items = item_plms(ram)
    assert items == (
        ItemPlm(
            slot=1,
            plm_id=0xEF07,
            item_name="varia_suit",
            variant="visible",
            bx=14,
            by=9,
            px=14 * 16 + 8,
            py=9 * 16 + 8,
            inst=0xE2BB,
            arg=0x0004,
        ),
    )


def test_env_rom_path_and_search_env_factory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    rom_a = tmp_path / "seed_a.sfc"
    rom_b = tmp_path / "seed_b.sfc"
    rom_a.write_bytes(b"\x00" * 16)
    rom_b.write_bytes(b"\x00" * 16)

    assert common.env_rom_path(SimpleNamespace()) is None
    assert common.env_rom_path(SimpleNamespace(rom_path=None)) is None
    assert common.env_rom_path(SimpleNamespace(rom_path=rom_a)) == str(rom_a.resolve())

    # SearchEnvFactory is picklable and forwards rom_path + idle_loop.
    factory = common.SearchEnvFactory("snes9x", skip_dsp=True, rom_path=rom_a, idle_loop=0x808343)
    unpickled = pickle.loads(pickle.dumps(factory))
    assert unpickled.backend == "snes9x"
    assert unpickled.skip_dsp is True
    assert unpickled.rom_path == str(rom_a.resolve())
    assert unpickled.idle_loop == 0x808343

    calls: list[tuple[object, ...]] = []

    def fake_make_fast_env(rom_path: str | Path, *, render: bool = False, idle_loop: int = 0, skip_dsp: bool = False):
        calls.append((str(Path(rom_path).resolve()), render, idle_loop, skip_dsp))
        return SimpleNamespace(rom_path=Path(rom_path).resolve())

    monkeypatch.setattr(fastcore, "available", lambda: True)
    monkeypatch.setattr(fastcore, "make_fast_env", fake_make_fast_env)
    monkeypatch.setenv("FASTCORE", "1")
    monkeypatch.setenv("FASTCORE_SKIP_DSP", "1")

    env1 = unpickled()
    assert common.env_rom_path(env1) == str(rom_a.resolve())
    assert calls[-1] == (str(rom_a.resolve()), False, 0x808343, True)

    env2 = common.make_maprando_env(rom_b, render=True, skip_dsp=False, idle_loop=0)
    assert common.env_rom_path(env2) == str(rom_b.resolve())
    assert calls[-1] == (str(rom_b.resolve()), True, 0, False)

    # FASTCORE=0 with a non-default custom ROM raises a clear RuntimeError.
    monkeypatch.setenv("FASTCORE", "0")
    with pytest.raises(RuntimeError, match="cannot load custom ROM"):
        common.make_search_env(backend="snes9x", rom_path=rom_a)


def test_fastcore_rejects_rom_switch_in_same_process(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rom_a = (tmp_path / "a.sfc").resolve()
    rom_b = (tmp_path / "b.sfc").resolve()
    fake_em = SimpleNamespace(
        set_render=lambda on: None,
        set_idle_loop=lambda pc: None,
        set_smp_idle_skip=lambda on: None,
        set_skip_dsp=lambda on: None,
    )
    fake_env = SimpleNamespace(em=fake_em, rom_path=rom_a)
    monkeypatch.setattr(fastcore, "_ENV", fake_env)
    monkeypatch.setattr(fastcore, "_LOADED_ROM", rom_a)

    # Same ROM succeeds and returns cached env.
    assert fastcore.make_fast_env(rom_a) is fake_env

    # Switching ROM in the same process raises RuntimeError instead of returning the wrong ROM.
    with pytest.raises(RuntimeError, match="fastcore already loaded"):
        fastcore.make_fast_env(rom_b)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


@pytest.mark.rom
def test_rom_maprando_seed3_clipdata_and_plms() -> None:
    """Verify live clipdata + PLM classification on seed_3 Landing Site & Bubble Mountain."""
    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    root = _repo_root()
    seed3_dir = root / "roms" / "maprando" / "seed_3"
    seed3_rom = seed3_dir / "maprando_basic_seed3.sfc"
    boot_state = seed3_dir / "boot_landing.state"
    room2_state = seed3_dir / "room2_from_left.state"
    if not (seed3_rom.is_file() and boot_state.is_file() and room2_state.is_file()):
        pytest.skip("roms/maprando/seed_3 ROM or states not present")

    # If another ROM was already loaded into fastcore in this pytest process,
    # isolate in a subprocess so single-ROM-per-process is respected.
    if fastcore._LOADED_ROM is not None and fastcore._LOADED_ROM != seed3_rom.resolve():
        script = f"""
import json
from pathlib import Path
from retro_harness.env import read_state_bytes
from super_metroid.dev.common import env_rom_path, make_maprando_env
from super_metroid.plm import door_plms, item_plms
from super_metroid.ram import read_room_clipdata

env = make_maprando_env({str(seed3_rom)!r})
assert env_rom_path(env) == str(Path({str(seed3_rom)!r}).resolve())

env.em.set_state(read_state_bytes({str(boot_state)!r}))
cd0 = read_room_clipdata(env)
d0 = [(d.plm_id, d.color, d.direction, d.lock_kind, d.bx, d.by) for d in door_plms(env.get_ram())]

env.em.set_state(read_state_bytes({str(room2_state)!r}))
cd1 = read_room_clipdata(env)
d1 = [(d.plm_id, d.color, d.direction, d.lock_kind, d.bx, d.by) for d in door_plms(env.get_ram())]
i1 = [(it.plm_id, it.item_name, it.variant, it.bx, it.by, it.arg) for it in item_plms(env.get_ram())]
print(json.dumps({{"cd0": [cd0.width, cd0.height, int((cd0.clip == 0x9).sum())], "d0": d0, "cd1": [cd1.width, cd1.height], "d1": d1, "i1": i1}}))
"""
        proc = subprocess.run([sys.executable, "-c", script], check=True, capture_output=True, text=True)
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        assert payload["cd0"] == [144, 80, 16]
        assert [0xC85A, "yellow", "left", "power_bomb", 142, 70] in payload["d0"]
        assert [0xC878, "green", "right", "super", 1, 38] in payload["d0"]
        assert payload["cd1"] == [32, 64]
        assert {row[1] for row in payload["d1"]} == {"blue", "yellow", "red"}
        assert payload["i1"] == [[0xEEE3, "power_bomb", "visible", 20, 60, 0x40]]
        return

    from retro_harness.env import read_state_bytes

    env = common.make_maprando_env(seed3_rom)
    assert common.env_rom_path(env) == str(seed3_rom.resolve())

    # 1. Landing Site (seed_3/boot_landing.state)
    env.em.set_state(read_state_bytes(boot_state))
    cd0 = read_room_clipdata(env)
    assert (cd0.width, cd0.height) == (144, 80)
    assert cd0.clip.shape == (80, 144)
    assert cd0.bts.shape == (80, 144)
    assert int((cd0.clip == 0x9).sum()) == 16  # 4 doors × 4 transition tiles

    doors0 = door_plms(env.get_ram())
    by_id0 = {d.plm_id: d for d in doors0}
    assert 0xC85A in by_id0
    assert (by_id0[0xC85A].color, by_id0[0xC85A].direction, by_id0[0xC85A].lock_kind) == (
        "yellow",
        "left",
        "power_bomb",
    )
    assert (by_id0[0xC85A].bx, by_id0[0xC85A].by) == (142, 70)
    assert 0xC878 in by_id0
    assert (by_id0[0xC878].color, by_id0[0xC878].direction, by_id0[0xC878].lock_kind) == (
        "green",
        "right",
        "super",
    )
    assert (by_id0[0xC878].bx, by_id0[0xC878].by) == (1, 38)

    # 2. Bubble Mountain (seed_3/room2_from_left.state)
    env.em.set_state(read_state_bytes(room2_state))
    cd1 = read_room_clipdata(env)
    assert (cd1.width, cd1.height) == (32, 64)
    doors1 = door_plms(env.get_ram())
    assert {d.color for d in doors1} == {"yellow", "red", "blue"}
    assert {d.plm_id for d in doors1} == {0xC8BA, 0xC860, 0xC890}
    items1 = item_plms(env.get_ram())
    assert len(items1) == 1
    assert (items1[0].plm_id, items1[0].item_name, items1[0].variant) == (
        0xEEE3,
        "power_bomb",
        "visible",
    )
    assert (items1[0].bx, items1[0].by, items1[0].arg) == (20, 60, 0x0040)

    # Attempting to switch to seed_1 in the same process must raise RuntimeError.
    seed1_rom = root / "roms" / "maprando" / "seed_1" / "maprando_basic_seed1.sfc"
    if seed1_rom.is_file():
        with pytest.raises(RuntimeError, match="fastcore already loaded"):
            common.make_maprando_env(seed1_rom)


@pytest.mark.rom
def test_rom_maprando_seed1_moat_varia_in_subprocess() -> None:
    """Verify seed_1 Moat (Varia Suit) in an isolated subprocess (one ROM per process)."""
    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    root = _repo_root()
    seed1_dir = root / "roms" / "maprando" / "seed_1"
    seed1_rom = seed1_dir / "maprando_basic_seed1.sfc"
    moat_state = seed1_dir / "room2_from_left.state"
    if not (seed1_rom.is_file() and moat_state.is_file()):
        pytest.skip("roms/maprando/seed_1 ROM or state not present")

    script = f"""
import json
from retro_harness.env import read_state_bytes
from super_metroid.dev.common import make_maprando_env
from super_metroid.plm import door_plms, item_plms
from super_metroid.ram import is_item_bit_set, read_item_bits, read_room_clipdata

env = make_maprando_env({str(seed1_rom)!r})
env.em.set_state(read_state_bytes({str(moat_state)!r}))
cd = read_room_clipdata(env)
doors = [(d.plm_id, d.color, d.direction, d.lock_kind, d.bx, d.by) for d in door_plms(env.get_ram())]
items = [(it.plm_id, it.item_name, it.variant, it.bx, it.by, it.arg) for it in item_plms(env.get_ram())]
ibits = read_item_bits(env)
collected = is_item_bit_set(ibits, items[0][5]) if items else None
print(json.dumps({{"shape": [cd.width, cd.height], "doors": doors, "items": items, "collected": collected}}))
"""
    proc = subprocess.run([sys.executable, "-c", script], check=True, capture_output=True, text=True)
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["shape"] == [32, 32]
    assert payload["doors"] == [[0xC8BA, "blue", "left", "closing", 30, 6]]
    assert payload["items"] == [[0xEF07, "varia_suit", "visible", 14, 9, 4]]
    assert payload["collected"] is False
