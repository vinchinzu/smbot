"""Shared development-only helpers for Super Metroid mid/endgame work.

These utilities door-warp, place Samus, and boot from local save states so
room slices can be iterated without a continuous power-on prefix. Continuous
acceptance still forbids progression writes and post-boot state loads.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import stable_retro as retro

from retro_harness.actions import idle_action
from retro_harness.cores import (
    CoreSpec,
    core_ids,
    detect_state_backend,
    get_core,
    raw_state_size,
)
from retro_harness.env import add_custom_integrations, make_env, read_state_bytes, write_state_bytes
from super_metroid.paths import GAME, GAME_DIR, SHARED_ROM
from super_metroid.ram import (
    ADDR_DOOR_DEF_PTR,
    ADDR_GAME_STATE,
    ADDR_INVINCIBILITY_TIMER,
    ADDR_KNOCKBACK_TIMER,
    GameplayPhase,
    parse_env_state,
    write_wram_u16,
)


BACKENDS = core_ids()
# $80:8343 LDA $05B4 / BNE: the main loop waiting for the NMI handler to clear its flag.
WAIT_FOR_NMI = 0x808343
BACKEND_ENV = "RETRO_SM_BACKEND"


def available_backends() -> tuple[str, ...]:
    """Return all currently registered Super Metroid backend IDs."""
    return core_ids()


def core_spec(backend: str) -> CoreSpec:
    """Return the :class:`CoreSpec` for ``backend``."""
    return get_core(backend)


def emulator_backend(recorded: str | None = None) -> str:
    backend = os.environ.get(BACKEND_ENV) or recorded or "snes9x"
    get_core(backend)  # validates against the live registry
    return backend


def _default_rom_path() -> Path:
    try:
        add_custom_integrations(GAME_DIR)
        return Path(retro.data.get_romfile_path(GAME, retro.data.Integrations.CUSTOM)).resolve()
    except Exception:
        return SHARED_ROM.resolve()


def make_dev_env(
    *,
    backend: str | None = None,
    movie: Path | None = None,
    rom_path: Path | str | None = None,
    render: bool = True,
    audio: bool = True,
    core_path: Path | str | None = None,
    options: dict[str, str] | None = None,
) -> Any:
    """Create the emulator used by headless scripts and live route skills."""
    backend = backend or emulator_backend()
    spec = get_core(backend)
    if spec.kind == "lsnes":
        from super_metroid.dev.lsnes import LsnesEnv

        return LsnesEnv(movie=movie)
    if movie is not None:
        raise ValueError(f"native movie playback is only supported on lsnes, not {backend!r}")
    if spec.kind == "libretro":
        from retro_harness.libretro import make_libretro_env

        resolved_rom = Path(rom_path).resolve() if rom_path is not None else _default_rom_path()
        return make_libretro_env(
            resolved_rom,
            backend=backend,
            core_path=core_path,
            options=options,
            render=render,
            audio=audio,
        )
    if spec.kind == "stable_retro":
        return make_env(GAME, "NONE", GAME_DIR, render_mode="rgb_array")
    raise ValueError(f"unsupported core kind {spec.kind!r} for backend {backend!r}")


def make_search_env(
    *,
    backend: str | None = None,
    skip_dsp: bool = False,
    rom_path: Path | str | None = None,
    idle_loop: int = WAIT_FOR_NMI,
    core_path: Path | str | None = None,
    options: dict[str, str] | None = None,
) -> Any:
    """Emulator for a rollout worker that only steps, restores and reads RAM.

    snes9x workers get the fast core (``retro_harness.fastcore``) when it is
    built: the same emulation without drawing, with CPU and SPC700 wait loops
    fast-forwarded bit-exactly. Libretro backends (``bsnes``, ``mesen_s``,
    ``snes9x_libretro``, ``smedit_snes9x``, etc.) load directly via
    ``retro_harness.libretro`` with video and audio capture disabled.
    ``FASTCORE=0`` turns off fastcore; ``FASTCORE_SKIP_DSP=0`` forces DSP on.
    """
    backend = backend or emulator_backend()
    spec = get_core(backend)
    if spec.kind == "libretro":
        from retro_harness.libretro import make_libretro_env

        resolved_rom = Path(rom_path).resolve() if rom_path is not None else _default_rom_path()
        return make_libretro_env(
            resolved_rom,
            backend=backend,
            core_path=core_path,
            options=options,
            render=False,
            audio=False,
        )
    use_skip_dsp = skip_dsp and spec.supports_skip_dsp and os.environ.get("FASTCORE_SKIP_DSP", "1") != "0"
    if rom_path is not None:
        resolved = str(Path(rom_path).resolve())
        if spec.kind == "stable_retro":
            from retro_harness import fastcore

            if fastcore.available() and os.environ.get("FASTCORE", "1") != "0":
                return fastcore.make_fast_env(resolved, idle_loop=idle_loop, skip_dsp=use_skip_dsp)
            default_rom: str | None = None
            try:
                add_custom_integrations(GAME_DIR)
                default_rom = str(
                    Path(retro.data.get_romfile_path(GAME, retro.data.Integrations.CUSTOM)).resolve()
                )
            except Exception:
                default_rom = None
            if default_rom is not None and resolved == default_rom:
                return make_dev_env(backend=backend)
        raise RuntimeError(
            f"cannot load custom ROM {resolved} without fastcore or a libretro core "
            f"(backend={backend!r}, FASTCORE={os.environ.get('FASTCORE', '1')!r}); "
            "build retro_harness/fastcore, keep FASTCORE enabled, or pick a libretro backend"
        )
    if spec.kind == "stable_retro":
        from retro_harness import fastcore

        if fastcore.available():
            add_custom_integrations(GAME_DIR)
            rom = retro.data.get_romfile_path(GAME, retro.data.Integrations.CUSTOM)
            return fastcore.make_fast_env(rom, idle_loop=idle_loop, skip_dsp=use_skip_dsp)
    return make_dev_env(backend=backend)


def env_rom_path(env: Any) -> str | None:
    """Return the resolved ROM path attached to ``env``, or ``None``."""
    p = getattr(env, "rom_path", None)
    if not p:
        return None
    return str(Path(p).resolve())


def make_maprando_env(
    rom_path: Path | str,
    *,
    backend: str | None = None,
    render: bool = False,
    skip_dsp: bool = False,
    idle_loop: int = WAIT_FOR_NMI,
) -> Any:
    """Create a headless/fast emulator directly for a Map Rando ROM."""
    selected = backend or emulator_backend()
    spec = get_core(selected)
    if spec.kind == "libretro":
        from retro_harness.libretro import make_libretro_env

        return make_libretro_env(Path(rom_path).resolve(), backend=selected, render=render, audio=False)
    from retro_harness import fastcore

    return fastcore.make_fast_env(
        Path(rom_path).resolve(),
        render=render,
        idle_loop=idle_loop,
        skip_dsp=skip_dsp,
    )


class SearchEnvFactory:
    """Picklable factory for persistent ``spawn`` search worker pools."""

    def __init__(
        self,
        backend: str,
        skip_dsp: bool = False,
        rom_path: Path | str | None = None,
        idle_loop: int = WAIT_FOR_NMI,
        core_path: Path | str | None = None,
        options: dict[str, str] | None = None,
    ) -> None:
        self.backend = backend
        self.skip_dsp = skip_dsp
        self.rom_path = str(Path(rom_path).resolve()) if rom_path is not None else None
        self.idle_loop = idle_loop
        self.core_path = str(Path(core_path).resolve()) if core_path is not None else None
        self.options = dict(options) if options else None

    def __call__(self) -> Any:
        return make_search_env(
            backend=self.backend,
            skip_dsp=self.skip_dsp,
            rom_path=self.rom_path,
            idle_loop=self.idle_loop,
            core_path=self.core_path,
            options=self.options,
        )


def endpoint_digest(env: Any) -> str:
    """Hash core state without lsnes movie history or save-file metadata."""
    native_digest = getattr(env, "snapshot_digest", None)
    return native_digest() if native_digest else hashlib.sha256(env.em.get_state()).hexdigest()


def state_backend(state: bytes) -> str:
    """Choose the core for a rollout worker receiving repository state bytes."""
    return detect_state_backend(state, default="snes9x")


def supports_state_slots(backend: str) -> bool:
    return get_core(backend).supports_state_slots


def supports_skip_dsp(backend: str) -> bool:
    return get_core(backend).supports_skip_dsp


def supports_fork(backend: str) -> bool:
    return get_core(backend).supports_fork


def supports_video(backend: str) -> bool:
    return get_core(backend).supports_video


def input_lag_offset(backend: str) -> int:
    return get_core(backend).input_lag_offset


def rollout_jobs(backend: str, requested: int = 0) -> int:
    """Choose worker count for ``backend`` (respecting ``RETRO_SM_MAX_JOBS``)."""
    default_jobs = 0
    try:
        default_jobs = get_core(backend).default_rollout_jobs
    except ValueError:
        default_jobs = 0
    jobs = requested or (default_jobs if default_jobs > 0 else max(1, (os.cpu_count() or 8) - 4))
    cap = int(os.environ.get("RETRO_SM_MAX_JOBS", "0") or 0)
    return min(jobs, cap) if cap > 0 else jobs


def tape_backend(report: dict[str, Any]) -> str:
    """Resolve a native proof artifact and reject a conflicting backend selection."""
    recorded = report.get("backend", "snes9x")
    backend = emulator_backend(recorded)
    if recorded != backend:
        raise ValueError(
            f"tape ledger was verified on {recorded}, selected {backend}; "
            "use tas.replay --tape to test its buttons on another backend"
        )
    return backend


def load_dev_state(env: Any, source: Path | str) -> None:
    state = read_state_bytes(source)
    recorded = state_backend(state)
    backend = getattr(env, "backend", "snes9x")
    if recorded != backend:
        raise ValueError(f"{source} belongs to {recorded}; select that backend to load it")
    env.em.set_state(state)


def boot_from_state(env: Any, source: Path, *, settle_frames: int = 5) -> Any:
    """Reset, load a save state, and idle a few frames."""
    env.reset()
    load_dev_state(env, source)
    state = parse_env_state(env)
    for _ in range(settle_frames):
        env.step(idle_action())
        state = parse_env_state(env)
    return state


def door_warp(
    env: Any,
    door_ptr: int,
    *,
    settle_frames: int = 900,
    expected_room: int | None = None,
) -> Any:
    """Trigger a door transition via ``door_def_ptr`` + game state 9.

    Waits until ordinary gameplay (game state 8) so multi-screen loads finish.
    Early exit on ``phase == ordinary`` alone is too aggressive: many warps sit
    in game state 11 with ``door_transition != 0`` for 50–100+ frames.
    """
    write_wram_u16(env, ADDR_DOOR_DEF_PTR, door_ptr)
    write_wram_u16(env, ADDR_GAME_STATE, 9)
    state = parse_env_state(env)
    for frame in range(settle_frames):
        env.step(idle_action())
        state = parse_env_state(env, frame=frame)
        room_ok = expected_room is None or state.room_id == expected_room
        if (
            room_ok
            and state.phase is GameplayPhase.ORDINARY_GAMEPLAY
            and state.game_state == 8
            and state.door_transition == 0
            and frame > 20
        ):
            break
    return state


def place_samus(env: Any, x: int, y: int, *, camera: bool = True) -> None:
    """Teleport Samus inside the current room (development only)."""
    write_wram_u16(env, 0x0AF6, x)
    write_wram_u16(env, 0x0AFA, y)
    if camera:
        # Keep camera roughly near Samus on wide rooms.
        write_wram_u16(env, 0x0911, max(0, x - 128))
        write_wram_u16(env, 0x0915, max(0, y - 112))


def free_place_if_stuck(
    env: Any,
    x: int,
    y: int,
    *,
    settle_frames: int = 30,
) -> Any:
    """If Samus is off-map/in wall (x/y wrap), place her in free air."""
    state = parse_env_state(env)
    if state.samus_x < 60000 and state.samus_y < 60000:
        return state
    place_samus(env, x, y)
    for _ in range(settle_frames):
        apply_dev_survivability(env)
        env.step(idle_action())
        state = parse_env_state(env)
    return state


def apply_dev_survivability(env: Any) -> None:
    """Refill energy/ammo and hold invincibility for spray-and-pray probes."""
    state = parse_env_state(env)
    if state.max_health > 0:
        write_wram_u16(env, 0x09C2, state.max_health)
    if state.max_missiles > 0:
        write_wram_u16(env, 0x09C6, state.max_missiles)
    if state.max_super_missiles > 0:
        write_wram_u16(env, 0x09CA, state.max_super_missiles)
    if state.max_power_bombs > 0:
        write_wram_u16(env, 0x09CE, state.max_power_bombs)
    write_wram_u16(env, ADDR_INVINCIBILITY_TIMER, 0x7FFF)
    write_wram_u16(env, ADDR_KNOCKBACK_TIMER, 0)


def select_weapon(env: Any, selected: int) -> None:
    """Set ``selected_item`` (0 beam, 1 missiles, 2 supers, 3 power bombs)."""
    write_wram_u16(env, 0x09D2, selected)


def enemy_hps(env: Any, n: int = 8) -> list[int]:
    """Read first ``n`` enemy HP words from low WRAM."""
    ram = env.get_ram()
    return [
        int(ram[0x0F8C + i * 0x40]) | (int(ram[0x0F8D + i * 0x40]) << 8)
        for i in range(n)
    ]


def save_dev_state(env: Any, path: Path) -> Path:
    """Write the current emulator state to ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    write_state_bytes(path, env.em.get_state())
    return path


def state_summary(env: Any, *, frame: int = 0) -> dict[str, object]:
    """Compact room/inventory snapshot for probe reports."""
    state = parse_env_state(env, frame=frame)
    return {
        "roomIdHex": f"0x{state.room_id:04X}",
        "samusX": state.samus_x,
        "samusY": state.samus_y,
        "itemsHex": f"0x{state.collected_items:04X}",
        "missiles": f"{state.missiles}/{state.max_missiles}",
        "supers": f"{state.super_missiles}/{state.max_super_missiles}",
        "powerBombs": f"{state.power_bombs}/{state.max_power_bombs}",
        "health": f"{state.health}/{state.max_health}",
        "enemy0Hp": state.enemy0_hp,
        "numEnemies": state.num_enemies,
        "pose": state.pose,
        "developmentOnly": True,
    }
