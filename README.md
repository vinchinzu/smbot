# Super Metroid RL

Machine-searched Clean speedruns, native TAS frame-shaving, and a blind
**Map Rando** solver for Super Metroid on `stable-retro` (`snes9x`) and
in-process `bsnes_v085`, built from reusable reactive skills. Split out of the
`retro` multi-game monorepo on 2026-12-02. Game status, plan, and commands live
in [`snes/super_metroid/AGENTS.md`](snes/super_metroid/AGENTS.md) and
[`snes/super_metroid/docs/STATUS.md`](snes/super_metroid/docs/STATUS.md).

## Overall Goals & Verified Progress

| Track | Overall Goal | Current Verified Best | Reference / Target | Details |
|---|---|---|---|---|
| **Any% Clean Speedrun (PRKD)** | Power-on → credits with reusable reactive skills (`0` loads, `0` RAM writes, `0` detours) approaching WR pace | **`44:54.75`** Ceres→Ship (`161,685f`; `183,645f` power-on→credits; **58/202 rows ≤ WR #2**; held `-98f` lead through Phantoon) | WR #2 (`40:43.08` / `146,585f` e2e; `+15,100f` gap) | [`STATUS.md`](snes/super_metroid/docs/STATUS.md) · [`plan.md`](snes/super_metroid/docs/plan.md#prkd-v7-pass-1-proof--445475-pass-2026-12-12) |
| **Any% TAS Frame-Shaving (`bsnes_v085`)** | Shave verified frames off Sniq's published Any% TAS (`#3653M`) with zero downstream desync | **`129,706f` (`35:58.212`, `-6f` / `-99.84 ms`)** — ship boarding `f129707`, takeoff `f130347`, credits `f130363` | Sniq Any% `#3653M` (`129,712f` / `35:58.312`) | [`TAS_SHAVE_GUIDE.md`](snes/super_metroid/docs/TAS_SHAVE_GUIDE.md) |
| **Blind Map Rando Bot (Basic → Intermediate)** | Complete randomized seeds blindly from power-on → objectives → Mother Brain → escape → credits (long-horizon track) | **5-seed 60-step Basic baseline:** `5/5` usable, `54/57` steps (`95%`), `23` rooms, `35` doors, `12` pickups (`S1=5/6, S2=4/6, S3=3/9`) · **Skill Census:** `32/43` ROM-PASS (`11` tracked gaps) | Basic full clear → Intermediate (`Medium`) full clear | [`MAPRANDO_SKILL_CENSUS.md`](snes/super_metroid/docs/MAPRANDO_SKILL_CENSUS.md) · [`plan.md`](snes/super_metroid/docs/plan.md#map-rando--agy-work-plan-2026-12-12) |
| **Assisted KPDR Spine (Bronze)** | Continuous power-on with energy + unlocked ammo assist only | **Phantoon K6 (`195,336f` ×2 exact)** | Full KPDR credits | [`STATUS.md`](snes/super_metroid/docs/STATUS.md#current-verified-tip-phantoon-k6) |
| **Super Norfair v1.1 HELL RBO (WIP)** | Clean power-on Reverse Boss Order under HELL heat (`$09EC=7`) | Route & runner scaffolded (`Acts 0–8`) | Full HELL RBO credits | [`ROUTE_SUPER_NORFAIR_RBO.md`](snes/super_metroid/docs/routes/ROUTE_SUPER_NORFAIR_RBO.md) |

### Any% Clean PRKD Progression (Audited Power-On → Credits)

| Version | Ceres → Ship | Frames (R1–R202) | Power-On → Credits | Rows ≤ WR #2 | Trail vs WR #2 (`146,585f`) | Detours |
|---|---:|---:|---:|---:|---:|---|
| KPDR V11 (`v11_tas_f`) | `1:05:46.22` | `236,773f` | `258,731f` | — | — | 0 |
| PRKD v1 (Seed A / B) | `57:10.35` / `57:26.25` | `205,821f` | `227,780f` | — | `+59,236f` | 1 (`0xDD2E`) |
| PRKD v3 | `53:19.15` | `191,949f` | `213,908f` | — | `+45,364f` | 1 |
| PRKD v4 (`opus_sub50`) | `49:57.93` | `179,876f` | `201,835f` | `36/202` | `+33,291f` | 1 (`R192`) |
| PRKD v5 (`integrated`) | `47:30.90` | `171,054f` | `193,013f` | `45/202` | `+24,469f` | **0** |
| PRKD v6 (`pass1`) | `46:50.70` | `168,642f` | `190,601f` | `46/202` | `+22,057f` | **0** |
| **PRKD v7 (`pass1`)** | **`44:54.75`** | **`161,685f`** | **`183,645f`** | **`58/202`** | **`+15,100f`** | **0** |

## Map Rando Room & Skill Census (Basic → Intermediate)

Map Rando progress is a long-horizon climb. To ground the blind bot in concrete
coverage across all **261 rooms** (`refs/sm-json-data`, **261/261** warpable via
**579** incoming bank-`$83` door pointers), [`skill_index.py`](snes/super_metroid/maprando/skill_index.py)
indexes every room's **Basic** (`Implicit + Basic`, **14** skills, **2,296** strats)
and **Intermediate** (Map Rando `Medium`, **17** additional skills, **3,960** total
strats `[+1,664]`) requirements plus **12** core execution mechanics, generates
settled mock room save states, and runs a **43-scenario live ROM census**.

| Census Group | Skills / Checks | Live ROM PASS | Tracked GAP | Wired in `maprando` | Partial | Unwired / Builder-Only |
|---|---:|---:|---:|---:|---:|---:|
| **Basic (`Implicit` + `Basic`)** | **14** (`9 + 5`) | **10** | **4** | 4 | 5 | 5 |
| **Intermediate (`Medium`)** | **17** | **11** | **6** | 3 | 2 | 12 |
| **Core Room Mechanics** | **12** | **11** | **1** | 10 | 1 | 1 |
| **Total** | **43** | **32** | **11** | **17** | **8** | **18** |

**Highest-impact Map Rando bot gaps (by rooms unlocked):**

- **Basic (`Implicit + Basic`):**
  - `canMidAirMorph` (38 Basic rooms, `partial` — ROM-PASS builder, needs Tier-0/1 wiring)
  - `canUseFrozenEnemies` + `canTrivialUseFrozenEnemies` (22 / 4 Basic rooms, **GAP** — no Ice freeze-platform skill)
  - `canShinespark` (15 Basic / 112 Intermediate rooms, `unwired` — ROM-PASS in `routes/skills/shinespark.py`, needs `maprando` dispatch)
  - `canUseGrapple` (14 Basic rooms, **GAP** — weapon select works, no Grapple-swing traversal)
  - `mech_speed_booster_blocks` (128 rooms, **GAP** — no Map Rando Speed-Booster block-breaking runner skill)
- **Intermediate (`Medium`):**
  - `canShinechargeMovement` (123 rooms, `unwired` — ROM-PASS builder)
  - `canSpringBallJumpMidAir` (80 rooms, **GAP**), `canIBJ` (49 rooms, **GAP** — general vertical IBJ), `canDownGrab` (42, `unwired`), `canSpeedyJump` (42, `unwired`), `canCrouchJump` (37, `unwired`), `canMidairShinespark` (30, `unwired`), `canDisableEquipment` (25, **GAP** — also prerequisite for `canGravityJump` [20] and `canSpringBallJumpMidAir` [80]), `canHorizontalShinespark` (20, `unwired`), `canBombHorizontally` (10, **GAP**), `canSpaceJumpWaterBounce` (8, **GAP**).

Full per-skill, per-mechanic, and area room tables live in
[`snes/super_metroid/docs/MAPRANDO_SKILL_CENSUS.md`](snes/super_metroid/docs/MAPRANDO_SKILL_CENSUS.md).

```bash
# Rebuild 261-room Basic + Intermediate index (snes/super_metroid/maps/maprando_skill_index.json)
QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
  uv run python -m super_metroid.maprando.skill_index --build --summary

# Generate all 33 census room mock saves (or any ad-hoc room+node+loadout)
QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
  uv run python -m super_metroid.maprando.skill_index --gen-saves
QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
  uv run python -m super_metroid.maprando.skill_index --room 0xA253 --node 4 --items Morph,SpaceJump --beams Ice

# Run the full 43-scenario live ROM skill census + pytest gate
QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
  uv run python -m super_metroid.maprando.skill_index --census
QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
  uv run pytest snes/super_metroid/tests/test_maprando_skill_census.py -m "rom or not rom"
```

## Layout

| Path | What |
|------|------|
| `snes/super_metroid/` | The `super_metroid` package: routes, skills, `maprando/` blind bot + skill census, splice/build, review, audits, docs |
| `retro_harness/` | Shared emulator, fastcore, input, state, recording, video and solver harness |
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

Save-state pins (`custom_integrations/SuperMetroid-Snes/`, including generated
`maprando_census/` mock saves), recordings and banked stems (`recordings/`,
including `speed_benchmarks/`, `maprando_bench/`, and `archive/`), human tapes
(`tasks/`), reference VODs and the `sm-json-data` clone (`refs/`), TAS movies
(`tas/ref/`), models and maps. They exist only on disk. Back them up separately.

## Tests

```bash
QT_QPA_PLATFORM=offscreen uv run pytest                     # harness core gate
QT_QPA_PLATFORM=offscreen uv run pytest snes/super_metroid/tests -m "not rom and not ml"
uv run pytest snes/super_metroid/tests -m rom               # needs the ROM
```

Never point pytest at `snes/super_metroid/` itself: `recordings/archive/`
holds wine prefixes whose `z:` link is `/`, so collection walks the whole disk.
