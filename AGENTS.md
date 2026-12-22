# Agent Instructions — super_metroid

Super Metroid Clean speedrun on stable-retro plus the shared `retro_harness`.
Split from the `retro` multi-game monorepo (`../retro`) on 2026-12-02; history
and `archive/*` tags before the split live there. Game rules, commands and
traps: [`snes/super_metroid/AGENTS.md`](snes/super_metroid/AGENTS.md).
Structure review ("gut"): [`CODING_STANDARDS.md`](CODING_STANDARDS.md).

## Layout

- `snes/super_metroid/`: the `super_metroid` package (import name stays
  `super_metroid`; `snes/` is on the path via pytest config and `setup.sh`).
  Keep this path: route profiles, recordings metadata and scripts hardcode it.
- `retro_harness/`: shared emulator, input, state, recording, video, solver.
  Genre packages (`platformer`, `fighters`, `adventure`) came along with it.
- `sm/`: parked lsnes Lua tree. Do not extend unless the owner reopens it.
- `roms/`, `recordings/`, `tasks/`, `refs/`, save states: gitignored, local only.

## Working Norms

- No hard LOC cap: keep one cohesive owner per file (`CODING_STANDARDS.md`).
  Prune dead code or merge into the Composer/shared skill; never split fake
  siblings (`foo_2.py`) or golf code to hit a line count.
- Save states under `snes/super_metroid/custom_integrations/<GameId>/`, never
  the repo root. Artifacts (`models/`, `logs/`, `recordings/`, `debug_*`,
  `maps/`) stay in the game tree.
- Local docs: `STATUS.md` = verified + one maturity gate; `plan.md` = future;
  `AGENTS.md` = commands/traps only.
- Natural entry: a segment is not route-ready until it clears from the real
  predecessor state.
- Harness changes → ROM eval for what they touch (`docs/TEST_TIERS.md`).

## Commands

```bash
./setup.sh                                                   # venv, extras, import paths
QT_QPA_PLATFORM=offscreen uv run pytest                      # harness core gate
QT_QPA_PLATFORM=offscreen uv run pytest snes/super_metroid/tests -m "not rom and not ml"
uv run python -m compileall -q retro_harness snes/super_metroid/{combat,routes,splice,review,tas,scripts}

# Fast core for rollout workers (once per machine; *.so and build/ are ignored)
S=snes/super_metroid/custom_integrations/SuperMetroid-Snes
IDLE_LOOP=808343 PYTHON=.venv/bin/python retro_harness/fastcore/build.sh --pgo $S/rom.sfc $S/dev_*.state
.venv/bin/python -m retro_harness.fastcore verify --rom $S/rom.sfc --idle-loop 808343 $S/dev_*.state
uv run pytest snes/super_metroid/tests/test_search_env.py -m rom   # fast env == stable-retro
```

## Traps

- Never run pytest, `find -L` or anything that follows symlinks over
  `snes/super_metroid/` or `recordings/archive/`: archived wine prefixes link
  `z:` to `/`.
- Prepend `QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy`
  to anything headless. The audit script opens an X display; use `Xvfb :97`.
- No linter is configured.
- Rollout workers get `make_search_env` (fast core when built). It never draws,
  so its save state differs from stable-retro in one renderer byte. Compare
  RAM, or mask `render_flag_offset`, never raw `get_state()` bytes.
  `FASTCORE=0` falls back. Rebuild and `verify` after a stable-retro upgrade.

## Landing the plane

1. Record remaining work in `snes/super_metroid/docs/plan.md`.
2. Run the ROM eval for files you changed.
3. Push only if asked; hand off with a one-line next action.
