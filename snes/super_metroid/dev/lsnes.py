"""Headless lsnes/bsnes v085 adapter for the Super Metroid route environment."""

from __future__ import annotations

import hashlib
import os
import select
import shutil
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import BinaryIO
from zipfile import BadZipFile, ZipFile

import numpy as np

from retro_harness.actions import SNES_ACTION_SIZE
from super_metroid.paths import SHARED_ROM, VANILLA_ROM_SHA1
from super_metroid.ram import SNES_WRAM_BANK

BACKEND = "lsnes"
CORE = "bsnes v085 (Compatibility core)"
LOW_WRAM = 0x2000
WRAM_SIZE = 0x20000
TIMEOUT = 30
BUTTON_WEIGHTS = 1 << np.arange(SNES_ACTION_SIZE)


class _Memory:
    def __init__(self, env: LsnesEnv):
        self._env = env

    @property
    def blocks(self) -> dict[int, bytes]:
        return {SNES_WRAM_BANK: self._env._full_wram()}

    def assign(self, *args: object) -> None:
        raise RuntimeError("lsnes route sessions expose read-only WRAM")


class _Core:
    def __init__(self, env: LsnesEnv):
        self._env = env
        self._mask = 0

    def set_button_mask(self, action: np.ndarray, player: int) -> None:
        values = np.asarray(action)
        if player != 0 or values.shape != (SNES_ACTION_SIZE,) or not ((values == 0) | (values == 1)).all():
            raise ValueError("lsnes requires a binary SNES-12 action for player 1")
        self._mask = int(values @ BUTTON_WEIGHTS)

    def step(self) -> None:
        self._env._step(self._mask)

    def get_state(self) -> bytes:
        self._env._request("save")
        return self._env._checkpoint.read_bytes()

    def set_state(self, state: bytes) -> None:
        try:
            with ZipFile(BytesIO(state)) as archive:
                if (
                    "savestate" not in archive.namelist()
                    or archive.read("coreversion").decode().strip() != CORE
                    or archive.read("rom.sha256").decode().strip() != self._env.rom_sha256
                ):
                    raise ValueError("lsnes checkpoint does not match this ROM and core")
        except (BadZipFile, KeyError) as exc:
            raise ValueError("lsnes requires a native lsnes save state") from exc
        self._env._checkpoint.write_bytes(state)
        self._env._request("load")
        self._env._read_ram()
        self._mask = 0


class LsnesEnv:
    """The controller-facing subset of RetroEnv, with native checkpoint bytes.

    Each reset boots an isolated process. Optional readonly movie playback
    delegates input polling to lsnes. Live sessions apply one SNES-12 action
    per frame, including opposing directions.
    """

    backend = BACKEND
    movie = None  # The fast controller loop uses this for stable-retro's BK2 recorder.

    def __init__(self, *, movie: Path | None = None):
        self._movie = movie.resolve(strict=True) if movie else None
        self._lsnes = shutil.which(os.environ.get("RETRO_SM_LSNES", "lsnes"))
        self._xvfb = shutil.which("Xvfb")
        if not self._lsnes or not self._xvfb:
            raise RuntimeError("lsnes backend requires native lsnes on PATH (or RETRO_SM_LSNES) and Xvfb")
        self._lsnes = str(Path(self._lsnes).resolve())
        rom = SHARED_ROM.read_bytes()
        if hashlib.sha1(rom).hexdigest() != VANILLA_ROM_SHA1:
            raise ValueError("lsnes backend requires the vanilla NTSC Super Metroid ROM")
        self.rom_sha256 = hashlib.sha256(rom).hexdigest()
        self.em = _Core(self)
        self.data = SimpleNamespace(memory=_Memory(self), update_ram=lambda: None)
        self._wram = b""
        self._ram = np.zeros(LOW_WRAM, dtype=np.uint8)
        self._lsnes_process: subprocess.Popen | None = None
        self._display_process: subprocess.Popen | None = None
        self._directory: tempfile.TemporaryDirectory | None = None
        self._requests: BinaryIO | None = None
        self._responses: BinaryIO | None = None
        self._log: Path | None = None

    @staticmethod
    def _pipe(*, read: bool) -> tuple[BinaryIO, int]:
        reader, writer = os.pipe()
        if read:
            return os.fdopen(reader, "rb"), writer
        return os.fdopen(writer, "wb"), reader

    def reset(self) -> tuple[None, dict]:
        self.close()
        self._directory = tempfile.TemporaryDirectory(prefix="retro-sm-lsnes-")
        directory = Path(self._directory.name)
        self._checkpoint = directory / "checkpoint.lsmv"
        self._log = directory / "lsnes.log"
        env = dict(os.environ)
        env.pop("WAYLAND_DISPLAY", None)
        env.pop("WAYLAND_SOCKET", None)
        env.update(
            GDK_BACKEND="x11",
            SDL_AUDIODRIVER="dummy",
            XDG_CONFIG_HOME=str(directory / "config"),
            XDG_DATA_HOME=str(directory / "data"),
            XDG_CACHE_HOME=str(directory / "cache"),
        )
        try:
            display, display_fd = self._pipe(read=True)
            with display:
                try:
                    self._display_process = subprocess.Popen(
                        [self._xvfb, "-displayfd", str(display_fd), "-screen", "0", "800x600x24",
                         "-nolisten", "tcp", "-ac", "-terminate"],
                        pass_fds=(display_fd,), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                finally:
                    os.close(display_fd)
                if not select.select([display], [], [], TIMEOUT)[0] or not (number := display.readline().strip()):
                    raise RuntimeError("Xvfb did not start")
            env["DISPLAY"] = ":" + number.decode()
            self._requests, input_fd = self._pipe(read=False)
            self._responses, output_fd = self._pipe(read=True)
            try:
                env.update(
                    RETRO_SM_LSNES_REQUESTS=f"/proc/self/fd/{input_fd}",
                    RETRO_SM_LSNES_REPLIES=f"/proc/self/fd/{output_fd}",
                )
                script = Path(__file__).with_name("lsnes_bridge.lua")
                args = [self._lsnes, f"--rom-a={SHARED_ROM}", f"--lua={script}"]
                args += [str(self._movie)] if self._movie else ["--rom-type=snes"]
                with (directory / "stdout.log").open("wb") as log:
                    self._lsnes_process = subprocess.Popen(
                        args, cwd=directory, env=env, pass_fds=(input_fd, output_fd),
                        stdout=log, stderr=subprocess.STDOUT,
                    )
            finally:
                os.close(input_fd)
                os.close(output_fd)
            mode = self._reply().decode()
            if (mode == "playback") != bool(self._movie):
                raise RuntimeError(f"unexpected lsnes startup mode {mode}")
            if CORE not in self._log.read_text(errors="replace"):
                raise RuntimeError(f"lsnes did not boot {CORE}")
            self._read_ram()
            self.em._mask = 0
            return None, {}
        except BaseException:
            self.close()
            raise

    def _failure(self, message: str) -> RuntimeError:
        details = []
        if self._log:
            for path in (self._log, self._log.with_name("stdout.log")):
                if path.is_file():
                    details.extend(path.read_text(errors="replace").splitlines()[-8:])
        return RuntimeError("\n".join([message, *details]))

    def _reply(self) -> bytes:
        assert self._responses is not None
        if not select.select([self._responses], [], [], TIMEOUT)[0]:
            raise self._failure("lsnes bridge response timed out")
        header = self._responses.readline()
        if not header or header[:1] not in (b"+", b"-"):
            raise self._failure("lsnes bridge exited or sent an invalid response")
        size = int(header[1:])
        payload = self._responses.read(size)
        if len(payload) != size:
            raise self._failure("lsnes bridge returned a truncated response")
        if header.startswith(b"-"):
            raise self._failure(payload.decode())
        return payload

    def _request(self, command: str) -> bytes:
        if self._requests is None:
            raise RuntimeError("reset the lsnes environment before use")
        try:
            self._requests.write(command.encode() + b"\n")
            self._requests.flush()
        except BrokenPipeError as exc:
            raise self._failure("lsnes bridge exited") from exc
        return self._reply()

    def _set_ram(self, low_wram: bytes) -> None:
        if len(low_wram) != LOW_WRAM:
            raise self._failure(f"lsnes returned {len(low_wram)} bytes for a {LOW_WRAM}-byte WRAM read")
        self._ram = np.frombuffer(low_wram, dtype=np.uint8)
        self._wram = b""

    def _read_ram(self) -> None:
        self._set_ram(self._request(f"read 0 {LOW_WRAM}"))

    def _full_wram(self) -> bytes:
        if not self._wram:
            self._wram = self._ram.tobytes() + self._request(f"read {LOW_WRAM} {WRAM_SIZE - LOW_WRAM}")
        return self._wram

    def get_ram(self) -> np.ndarray:
        return self._ram

    def snapshot_digest(self) -> str:
        return self._request("digest").decode()

    def _step(self, mask: int) -> None:
        self._set_ram(self._request(f"step {mask}"))

    def step(self, action: np.ndarray) -> tuple[None, float, bool, bool, dict]:
        self.em.set_button_mask(action, 0)
        self.em.step()
        return None, 0.0, False, False, {}

    def action_to_array(self, action: np.ndarray) -> list[np.ndarray]:
        return [action]

    def close(self) -> None:
        if self._requests is not None:
            try:
                self._requests.write(b"quit\n")
                self._requests.flush()
            except BrokenPipeError:
                pass
            finally:
                self._requests.close()
            self._requests = None
        for process in (self._lsnes_process, self._display_process):
            if process is None:
                continue
            try:
                process.wait(timeout=1 if process is self._lsnes_process else 0)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        self._lsnes_process = self._display_process = None
        if self._responses is not None:
            self._responses.close()
            self._responses = None
        if self._directory is not None:
            self._directory.cleanup()
            self._directory = None
