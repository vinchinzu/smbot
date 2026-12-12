# Agent Instructions: Super Metroid

Package `super_metroid` (disk: `snes/super_metroid/`). Goal: chain reusable
reactive skills into a sub-hour Clean speedrun. The same skills should serve
Map Rando, SMZ3, and talk-and-play. Verified facts:
`docs/STATUS.md`. Future work and the red-room list: `docs/plan.md`.
Words: `CONTEXT.md`. What counts as Clean: `docs/CLEAN_TRACK.md`.

## One line, one checkout

- One branch (`main`), one checkout, one route: `policies/route_profiles/v10_mainline.json`
  (ADR 0010). Do not add branches or worktrees for route work. Try an idea on a
  copied profile and stem, then promote the winning leg into the mainline.
- Old experiments are git tags `archive/*` in the retro monorepo this repo was
  split from (`../retro`, code; history before the split also lives there) and
  `recordings/archive/` (local data, e.g. `v7_tas_worktrees/`). Check the tag
  before rebuilding anything.
- `recordings/` is gitignored, so no tape is versioned. The banked V9 credits
  and V10 stems exist only on this disk; copy them elsewhere before risky work.

## How work gets done here

The machine searches. The agent writes what "cleared" means and what to try.

The emulator restores a saved frame bit-exact and steps 1,600 frames a
second per core (32 threads on this box). So a question like "does this
jump land" or "does this shot hit without contact" is answered by saving,
trying the candidates, and restoring. Do not answer it by editing a
constant and re-running a room, and do not model enemy motion by hand.
The ROM is the model.

Use TAS and human tapes to find techniques and establish an A/B time.
Implement the movement or fight as a skill driven by live pose, geometry,
inventory, and enemies. Test from the predecessor's real leave and vary the
entry when checking reuse. A faster skill is ready when the successor
settles with the resources it needs and the chain shows a net gain.

Splice faster skills at settled room boundaries and run the successors from
the new leave. Treat a shifted successor as a candidate for a reactive
skill. Record the generated buttons for the power-on proof with zero loads
and zero RAM writes.

No entry delays: enter at once and adapt. A skill that only works on some
entry frames needs a search from the live snapshot, not idle padding (the
builder has no delay race). A wait is fine when the game forces it or a
search shows it ends the room sooner; have the skill print it and say why.
Check reuse across many entry offsets (offsets are a test input, never part
of the route). After a boss, take the drops.

## Commands

```bash
# Which rooms the machine already clears from the human tapes (2 min)
uv run python snes/super_metroid/scripts/tools/tape_census.py
uv run python snes/super_metroid/scripts/tools/tape_census.py --rows 40-60

# One room from a save state, headed, for looking at a red row
uv run python snes/super_metroid/scripts/probe/kpdr.py pure <hop> --source <pin> --headed
./snes/super_metroid/play <pin> --headed

# Assisted run to Phantoon (the verified tip in STATUS; not the Clean goal)
uv run python snes/super_metroid/scripts/record/continuous.py --to phantoon --no-video

# Speed benchmark vs standard 0:56:28.88 KPDR splits + swappable route policies
uv run python -m super_metroid.splice benchmark
uv run python -m super_metroid.splice policy list
uv run python -m super_metroid.splice policy ab <policy> <rule_id>

# Video review: telemetry, segment timings, findings, sidebar video (docs/VIDEO_REVIEW.md)
uv run python -m super_metroid.review trace STEM
uv run python -m super_metroid.review report STEM --base OLD_STEM

# Mainline (V10): build from power-on, then audit; the video comes from `review video`
uv run python -m super_metroid.splice policy build \
  snes/super_metroid/policies/route_profiles/v10_mainline.json \
  --source-stem snes/super_metroid/recordings/speed_benchmarks/v9_ridley_to_credits_sol/v9_ridley_credits_clean \
  --stem snes/super_metroid/recordings/speed_benchmarks/v10_mainline/NEW_clean --no-checkpoint-seed
uv run python snes/super_metroid/scripts/tools/audit_master_tape.py \
  --stem speed_benchmarks/v10_mainline/NEW_clean
uv run python -m super_metroid.review video STEM --out OUT.mp4   # after `review trace STEM`
```

The route is one file of legs and executors ([ADR 0010](docs/adr/0010-route-of-legs-compiled-to-a-tape.md)).
A new movement leg starts as a beam leg (`routes/skills/beam.py`: guide line
from a human/TAS/older trace, goal box, chord set) before any hand-tuned
constants. `splice policy flatten` recovers the executors behind any stem.

Prepend `QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy`
to anything headless.

## Rules

- Stable-retro snes9x is the default. For native movie replay, Clean skill
  probes, and lsnes checkpoints, use the [Sniq route workflow](docs/routes/ROUTE_SNIQ_100.md#native-lsnes).
  Keep checkpoints on their recording backend. Use SNES-12 tapes to test
  inputs across cores.
- Run the census before replacing a row. Use `as_recorded` and `retimed`
  as baselines for faster skills.
- A red room gets a search or a rollout fight, in the existing owner
  module. Not a new runner, not a new board, not a new glossary word.
- Count progress in rooms on the master tape from power-on. A room cleared
  from a human start state is a candidate, not progress.
- Start speed work from the latest Clean master. Carry each improvement
  forward on its candidate stem and repair joins from the candidate's actual
  leave. Promote after the full power-on replay and independent audit pass.
  Preserve prior tape pairs for explicit replay with `--stem`.
- No energy, ammo, item, capacity, boss, door, pose, or timer writes on
  the Clean path — including Clean development probes (read-only RAM and
  save/restore lookahead only). The assisted Phantoon run keeps its own
  contract (`docs/ASSIST_CONTRACT.md`) and its artifacts are never overwritten.
- While iterating, verify from saved row states (`review trace STEM` writes
  them): no per-session power-on replay or audit (owner, 2026-11-30).
- When proving the whole run: the power-on build proof, then the independent
  ROM audit, plus the committed audit script if the working copy differs. Use
  the candidate stem and report the audited rows.
  [Replay and audit commands](docs/SPEED_SPLITS.md#v5-through-credits)
- STATUS changes only from a power-on replay.
- A video starts at Ceres entry and shows the run clock, segment clock, last
  split and every segment against 55:00 (`review video`,
  [docs](docs/VIDEO_REVIEW.md#sidebar)).

## Traps

- A tape slice ends on the frame the room id changes. Hold the last press
  through the door or the replay stops one frame short.
- Door settle: wait for game state 8. State 11 can last 50-100+ frames.
- High WRAM (`$7E:D820+`): `read_bank7e_wram` / `write_wram_u8`. Raw
  `get_ram()[0xD820]` is open-bus garbage.
- Morph bombs are X while morphed, not A. Hop `side` is D-pad LEFT/RIGHT.
  Shoulders are L/R.
- RNG is `$05E5`; boot writes `$0061` after clearing WRAM. A restore puts
  it back, so a rollout sees the real future. See `docs/RNG.md`.
- The human tapes were recorded with energy and ammo refills on. A room
  that clears with a full tank on tape may not on the Clean chain. The
  census prints the energy each room ends with.
- Human slices assume the beam is selected. Clean often arrives with Super
  or Grapple selected, so the slice's first X fires the wrong weapon (rows
  299, 313). OR Item Cancel (Y, index 1) into one frame; timing stays
  identical. It does nothing while input is ignored (door, elevator ride:
  row 313 needs frame 460, not 0).
- Rows 307+ come from other recordings that start mid-room. Row 307 (Landing
  Site) enters at the far door, not where the slice starts; bridge with a
  short run-left prefix, then join the slice at the matching offset.
- The board's `live` segment rows point at the wrong tape slice. Rebuild
  the board before trusting those 28 rows.
- `bd` (beads) is gone from this clone. Open work lives in `docs/plan.md`.
- Beam searches use a `spawn` pool, which re-imports the main module in every
  worker. A probe script that runs a beam (directly or via a skill) without
  `if __name__ == "__main__":` respawns itself until the box hits load 100.
- A climb searched without the footing rule bounces: it jumps in place because
  waiting reads as a loop and falls cost nothing. Set `max_drop`, `miss_cost`
  and `footing_quota` and chain the legs with `play_climb`
  (`red_tower/beam_climb.py`). Start a long jump's leg far enough back for its
  run-up (walking backwards looks like lost progress), and split legs only at a
  seat that cannot be handed over mid-air. Guide lines traced from a tape beat
  hand-drawn ones on wall-kick routes.
- A beam guide must start where the leg starts: progress only looks a few
  segments ahead, so a guide that begins elsewhere ranks every path alike and
  finds nothing. A long jump also needs entry speed the search cannot walk back
  for; hold the direction through an item box to keep it (`wave/searched.py`).
- A shot that pays off later (a gate switch, 30f) gets pruned before it lands.
  Reward the shot in flight (`double_to_wave.py`), and cap ammo with
  `need` / `goal_words` or the search wastes Supers.
- A shot fired from a still camera dies about 64 px past the screen edge. To
  open a far door ahead of a shinespark, fire just before the flight so the
  camera carries the shot (Moat, `wrecked_ship/moat.py`). A stored spark keeps
  its timer through a door; Up or an aim shoulder arms it in mid-air.
- The NTSC short charge ticks only when the run starts on the right phase of
  the standing animation. Search the turn and plant lengths from the live
  snapshot instead of fixing them.
- A yellow door opens only if the Power Bomb is close enough (Kihunter to
  Moat: within about 245 px) and the blast lands 107-130f after laying. Lay it
  early and move during the fuse.
- A one-block gap takes a ball only within 2 px of height: jump, then morph
  with A still held (`D+A`; a bare `D` cuts the jump). Without that chord the
  search finds nothing (`wrecked_ship/gravity_run.py`).
- A beam leg that must wait for a bomb needs the footing rule (`max_drop`),
  or standing still reads as a loop.
- A gray door that counts kills: `beam.clear_room`. Its ammo `reserve` is a
  condition of leaving, so a reserve that drops cannot refill stalls the search;
  put those weapons in `keep` too.
- Replayed rows press Select a fixed number of times. An empty weapon slot lands
  them on the wrong item, so a room upstream must not spend the last Super (row
  152 never laid its Power Bomb).
- A beam leg across spikes needs the invulnerability timer (`$18A8`) in `watch`,
  a low `energy_weight` and `max_damage`, or it dies at the first hit
  (`wrecked_ship/gravity_run.py`, Bowling Alley).
- `audit_master_tape.py` imports `retro`, which opens an X display even headless.
  If it cannot connect, run `Xvfb :97 &` and prefix `DISPLAY=:97`.
- `policy flatten` only recovers rows whose executor ran in that build.
  Re-running the skill behind a `saved+idle` row changes the state downstream
  (it broke the no-Spazer pit hops at r48 on the first try).
- A door leg can settle with Samus drifting back into the closing hatch, where
  she stays stuck. Pass `beam.play_door_leg(ready=...)` a check that she can
  still run on (`tourian/searched.py`).
- A beam does not get through a door that is still opening (red hatch, eye
  door): standing still reads as a loop. Race the shot and hop timing instead.
- A locked screen holds Samus at its edge: Big Boy's keeps her in x 517-763
  until the Baby lifts off its meal (`tourian/searched.py`, baby skip).
- An elevator takes a Down press only from Samus standing at rest; a press while
  she is still braking crouches her (`wrecked_ship/ocean_return.py`).
- A Power Bomb opens a hatch about 180 px below it, not 256.
- A search that must break shot blocks, or wait on an enemy, needs those in its
  key and reward (`watch`, `reward`, shots in flight), or the paths merge.
- Ammo at Draygon comes from Botwoon, which stops spending at its reserve; any
  change upstream re-rolls it (`botwoon:play_botwoon_stocked`).
- A build imports skills lazily from the checkout. When another session is
  editing, build from a frozen copy of `retro_harness/` and the package.
- Soft max ~2000 LOC per file: merge into the owner or delete. Where
  files go: `docs/ARCHITECTURE.md`.
