"""The Clean playback guards and the power-on proof's ROM gate (splice/assemble.py)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from super_metroid.splice.assemble import AssembleError


class _FakeEm:
    def __init__(self) -> None:
        self.states: list[tuple[Any, ...]] = []

    def set_state(self, *args: Any, **kwargs: Any) -> None:
        self.states.append(args)


class _FakeEnv:
    def __init__(self) -> None:
        self.loads: list[tuple[str, tuple[Any, ...]]] = []
        self.em = _FakeEm()

    def load(self, *args: Any, **kwargs: Any) -> None:
        self.loads.append(("load", args))

    def load_state(self, *args: Any, **kwargs: Any) -> None:
        self.loads.append(("load_state", args))


class _FakeSession:
    def __init__(self) -> None:
        self.env = _FakeEnv()
        self.frame = 0


def test_clean_guards_count_attempted_loads_and_writes() -> None:
    from super_metroid.splice.assemble import _guard_loads, _guard_writes

    sess = _FakeSession()
    loads = [0]
    restore_loads = _guard_loads(sess, loads)
    try:
        with pytest.raises(AssembleError) as exc:
            sess.env.em.set_state(b"x")
        assert exc.value.code == "assemble.load"
        assert loads == [1]
    finally:
        restore_loads()

    class _Mem:
        blocks = {0: bytearray(8)}

        def assign(self, *args: Any) -> None:
            pass

    class _Data:
        memory = _Mem()

        def set_value(self, *args: Any) -> None:
            pass

    env = SimpleNamespace(data=_Data(), em=SimpleNamespace(set_ram=lambda *a: None), set_ram=lambda *a: None, set_value=lambda *a: None)
    writes = [0]
    restore_writes = _guard_writes(env, writes)
    try:
        for fn in (lambda: env.data.set_value("health", 99), lambda: env.data.memory.assign(0, "u8", 1), lambda: env.set_value("health", 99)):
            with pytest.raises(RuntimeError, match="forbids RAM writes"):
                fn()
        assert writes == [3]
    finally:
        restore_writes()


def test_clean_chain_rejects_non_vanilla_rom(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid import paths as sm_paths
    from super_metroid.splice.assemble import replay_tape_chain

    fake_rom = tmp_path / "rom.sfc"
    fake_rom.write_bytes(b"not-vanilla-rom")
    monkeypatch.setattr(sm_paths, "SHARED_ROM", fake_rom)
    stem = tmp_path / "bad_clean"
    stem.with_suffix(".json").write_text("{}\n")
    with pytest.raises(ValueError, match="vanilla ROM"):
        replay_tape_chain(stem=stem)


@pytest.mark.rom
def test_clean_write_guard_blocks_actual_emulator_writers() -> None:
    from retro_harness.actions import idle_action
    from super_metroid.dev.common import make_dev_env
    from super_metroid.ram import write_wram_u16
    from super_metroid.splice.assemble import _guard_writes

    env = make_dev_env()
    env.reset()
    restore = _guard_writes(env)
    try:
        with pytest.raises(RuntimeError, match="forbids RAM writes"):
            write_wram_u16(env, 0x09C2, 77)
        with pytest.raises(RuntimeError, match="forbids RAM writes"):
            env.set_value("health", 77)
        block = next(iter(env.data.memory.blocks.values()))
        assert memoryview(block).readonly
        env.step(idle_action())  # The emulator itself must still update RAM.
    finally:
        restore()
        env.close()
