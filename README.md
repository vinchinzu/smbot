# Super Metroid RL

Machine-searched Clean speedrun of Super Metroid on stable-retro (snes9x),
built from reactive skills chained room by room. Split out of the `retro`
multi-game monorepo on 2026-12-02. Game status, plan, and commands live in
[`snes/super_metroid/AGENTS.md`](snes/super_metroid/AGENTS.md) and
[`snes/super_metroid/docs/STATUS.md`](snes/super_metroid/docs/STATUS.md).

## Layout

| Path | What |
|------|------|
| `snes/super_metroid/` | The `super_metroid` package: routes, skills, splice/build, review, audits, docs |
| `retro_harness/` | Shared emulator, input, state, recording, video and solver harness |
| `sm/` | Parked lsnes Lua tree (rr2-β25), see `sm/AGENTS.md` |
| `docs/` | Repo-wide process docs carried over from the monorepo (benchmark spec, full-run process, test tiers) |
| `roms/` | Your ROMs (gitignored) |

The game keeps its monorepo path `snes/super_metroid/` so the paths baked
into route profiles, recordings metadata and scripts stay valid.

## Setup

```bash
./setup.sh          # uv venv + `uv sync --all-extras` + .pth for `import super_metroid`
```

ROMs are not in Git. Put these in `roms/`:

| File | SHA-1 |
|------|-------|
| `SuperMetroid.sfc` (NTSC, unheadered) | `da957f0d63d14cb441d215462904c4fa8519c613` |
| `SuperMetroid_Practice.sfc` | built by `snes/super_metroid/scripts/setup_practice_rom.py` |

`snes/super_metroid/custom_integrations/*/rom.sfc` are relative symlinks into
`roms/`.

Host tools some paths need (not vendored): `ffmpeg` (video), `Xvfb`
(headless audits and lsnes), `yt-dlp` (reference VODs), native lsnes
rr2-β25 at `~/.local/opt/lsnes-rr2-beta25/lsnes` or `$RETRO_SM_LSNES`
(lsnes backend, `sm/`), BizHawk 2.11 (`tas/oracle`).

## Local data (gitignored, not in the first commit)

Save-state pins (`custom_integrations/SuperMetroid-Snes/`), recordings and
banked stems (`recordings/`, including `speed_benchmarks/` and `archive/`),
human tapes (`tasks/`), reference VODs and the `sm-json-data` clone
(`refs/`), TAS movies (`tas/ref/`), models and maps. They exist only on disk.
Back them up separately.

## Tests

```bash
QT_QPA_PLATFORM=offscreen uv run pytest                     # harness core gate
QT_QPA_PLATFORM=offscreen uv run pytest snes/super_metroid/tests -m "not rom and not ml"
uv run pytest snes/super_metroid/tests -m rom               # needs the ROM
```

Never point pytest at `snes/super_metroid/` itself: `recordings/archive/`
holds wine prefixes whose `z:` link is `/`, so collection walks the whole disk.
