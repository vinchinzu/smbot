# Agent Instructions: Super Metroid

Package `super_metroid` (disk: `snes/super_metroid/`). Goal: chain reusable
reactive skills into a sub-hour Clean speedrun. The same skills should serve
Map Rando, SMZ3, and talk-and-play. Verified facts:
`docs/STATUS.md`. Future work and the red-room list: `docs/plan.md`.
Words: `CONTEXT.md`. What counts as Clean: `docs/CLEAN_TRACK.md`.

## One route, banks as versions

- One branch (`main`), one checkout, one route profile:
  `policies/route_profiles/prkd_v11.json` (the v9/v10/v11 profiles are the
  same 202 rules). A **version is a row bank**: `scratch/prkd_vN_rows` holds
  one `v4_row_NNN.npy` tape and entry state per row. Try an idea in a forked
  bank, never a branch or worktree. The record is the bank with the lowest
  proven total (`docs/STATUS.md`).
- Other routes are banks too. A bank with its own `bank.json` and
  `profile.json` (written by `bank import`) carries its rows and rules, so
  every bank command runs it: the KPDR v11 run (1:05:46) is `kpdr_v11_rows`.
  Its rows without a rule replay all their banked buttons, retimed by idle
  frames. A rule's `target` may be a list: one skill per room of a row that
  spans several. `kpdr_v12_rows` (KPDR on today's and PRKD's skills) is
  unfinished: see `docs/plan.md` before using it.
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

The run is finished and proven (about 42 minutes). The work now is taking
frames off a 202-room chain whose rooms are coupled by energy, ammo, RNG and
the exact exit state. The rules follow from that (owner, 2026-12-16):

1. **The chained total is the measure.** Judge a change by the frames from
   the changed row to the credits, re-chained from real entries, not by its
   own room. A room win that spends resources is paid for downstream (v11:
   R044's second hit cost Phantoon 1,955f; the R115 and R117 hits cost R118
   its Kzan boost, 233f).
2. **Any Clean input is fair, delays included.** Waiting, a slower exit, a
   shot timed to fish a drop or a boss phase, a refill detour: take it when
   the chained total says so. The skill prints each chosen wait and its
   reason, so a video review can tell intent from a stall.
3. **Choose by rollout, not by order.** Where a skill has alternatives (clean
   or damage line, two guides, refill or skip), use `routes/skills/race.py:best_line`
   to play each on a rollout from the live snapshot, score frames plus economy
   (`routes/economy.py:gate_cost`), and replay the winner's recorded buttons. Do
   not hard-code "try A, else B". Restore only rollouts, never the recording session.
4. **Robust to entry.** Every upstream change re-rolls RNG and shifts
   subpixels. Test a skill from several banks' entries for its row; one that
   clears only its tuned entry stops the next chain.
5. **Economy thresholds are route data.** Centralize them in `routes/economy.py`
   (`PRKD_GATES`, `gate_warnings`, `load_zeni_ledger`): E≥100 into R118 (Kzan
   boost), E≥88 into R172 (crab spark), E≥65 and S≥2 at R178 (ship skip), E<30
   turning drops to Energy. Do not bury them as local constants.

Use TAS and human tapes to find techniques and an A/B time; implement the
movement or fight as a skill driven by live pose, geometry, inventory and
enemies. After a boss, take the drops.

## Commands

```bash
H="QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy"
B="uv run python -m super_metroid.splice bank"   # from the repo root

# The work loop on a bank (splice/bank.py)
$B fork prkd_v12_pass3_rows prkd_v13_rows              # record bank (STATUS); never change it
env $H $B chain prkd_v13_rows 115 118 --jobs 10   # dry run from the real R115 entry
env $H $B chain prkd_v13_rows 115 118 --offsets 0,3,7,13   # reuse test
# From a changed entry, try the shortest eligible tapes on rollouts, then solve misses.
env $H $B chain prkd_v13_rows 127 130 --reuse-from prkd_v8_rows --reuse-from prkd_v8_p1_rows --reuse-from prkd_v12_pass3_rows
# From a matching entry, replay a solved span. With --write, verify the whole span before storing.
env $H $B chain prkd_v13_rows 116 126 --replay-from prkd_echo_v2_rows
env $H $B chain prkd_v13_rows 131 202 --write     # continue from the last verified exit
# Re-chain and take frames off every row from its real entry. Fork first; resumes per row. Uses 28 workers.
env $H $B squeeze prkd_v16_sq_rows 65 202 --reuse-from prkd_v15_pass3_rows
env $H $B diff prkd_v13_rows prkd_v12_pass3_rows       # frames + exit E/M/S/PB + !GATE warnings per row
env $H $B zeni prkd_v12_pass3_rows --top 25            # rank vs WR + 14-VOD Zeni spread, stock & VOD clips
env $H $B check prkd_v13_rows --rows 115-202      # each row replays to the next entry
env $H $B status kpdr_v11_rows                    # total, skill rows vs stored buttons
env $H $B import STEM kpdr_v12_rows --profile P   # cut a proven stem (+ row report) into a bank
env $H uv run python -m super_metroid.splice chain --replay --stem STEM  # re-prove a stem
env $H $B assemble prkd_v13_rows prkd_v13_pass1 --against prkd_v12_pass3_rows  # tape + power-on proof
Xvfb :97 & DISPLAY=:97 uv run python snes/super_metroid/scripts/tools/audit_master_tape.py \
  --stem speed_benchmarks/prkd_v13/prkd_v13_pass1_clean           # independent audit

# Map Rando: practise any room, bank what clears, reuse it on any seed (docs/tasks/MAPRANDO_STREAM_PLAN.md)
G="uv run python -m super_metroid.maprando.gym"
env $H $G sweep --tier bank --jobs 18 --out A.jsonl    # regression sweep, ~3 min; tiers: controller, bank, search
env $H $G report B.jsonl --baseline A.jsonl            # worst rooms, fixed and broken edges
env $H $G sweep --tier search --failed-in A.jsonl      # pre-solve failures into the bank (hours)
env $H $G transfer TAPE.npz ...                        # share of real slow steps the bank clears
env $H uv run python -m super_metroid.maprando --rom R --spoiler S --record T --bank --step-seconds 120
# Many seeds, power-on, one directory each (tape, ledger, log, failure cases). Never resumes or overwrites.
M="uv run python -m super_metroid.maprando.bench"
env $H $M --seeds 6-9 --record-dir DIR --bank BANK --timeout 3000 --parallel 4 --jobs 16  # --jobs is the total; --holdout for blind seeds
env $H $M --report DIR                 # true speed, attempts, resumes, wasted time. Quote these, not the step log
env $H $G cases DIR --tier search      # replay the run's real failures from their entry states

# One room from a save state, headed, for looking at a slow row
uv run python snes/super_metroid/scripts/probe/kpdr.py pure <hop> --source <pin> --headed

# Video review: telemetry, segment timings, findings, WR-paced video (docs/VIDEO_REVIEW.md)
uv run python -m super_metroid.review trace STEM
uv run python -m super_metroid.review video STEM --out OUT.mp4   # after `review trace STEM`
```

Use verified donor ranges only. `--reuse-from` accepts the first tape by
length that settles with matching progression and no larger resource deficit
than at entry. A faster tape can also win if it matches that qualifying
exit's progression and leaves at least as much of every resource from
the same live entry. Add `--sync-lag` to also race the original approach
with its final door retimed, and a version that skips donor lag frames
and repeats pending inputs during live lag. Both face the same exit and
RAM checks. RNG, pose and later costs can change. Omit reuse on the row
whose skill you are testing. `--replay-from` requires matching RAM at entry
and every successor, including the entry after END. A partial write leaves
the old suffix unverified. Resume at END+1.

A chain prints every row's frames, its change against the bank, v8 pass 1
and the WR room, then the exit economy. Long chains run unattended under
`nohup ... > LOG`; read the log, do not hold a session open.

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
- Baselines for a row: every older bank's time for it and the WR room table
  (`docs/routes/PRKD_WR_ROOMS.csv`; its door transitions are not split like
  ours, so treat a room gap under ~40f as noise).
- A slow room gets a search or a rollout fight, in the existing owner
  module. Not a new runner, not a new board, not a new glossary word.
- Count progress in frames on a bank: the chain ledger while iterating, the
  power-on proof and independent audit to claim it.
- Start from the record bank. Fork it, re-chain with `--write` from the
  earliest changed row to R202 (a version bump lands every fix), then prove
  and audit. Promote only when the proven total beats the record. Keep old
  banks; they are the cross-entry test set.
- No energy, ammo, item, capacity, boss, door, pose, or timer writes on
  the Clean path — including Clean development probes (read-only RAM and
  save/restore lookahead only). The assisted Phantoon run keeps its own
  contract (`docs/ASSIST_CONTRACT.md`) and its artifacts are never overwritten.
- While iterating, chain from the bank's entry states: no power-on replay or
  audit per session (owner, 2026-11-30). Prove (`bank assemble`) and audit
  only a finished bank.
- STATUS changes only from a power-on replay.
- A video starts at Ceres entry: the game at 4x and one strip of at most a
  quarter of the frame with the run clock, room and split pace against the PRKD
  WR, and a scrolling input roll, never a drawn pad (`review video`,
  [docs](docs/VIDEO_REVIEW.md#strip)).

## Traps

- The room gym writes RAM (`$078D`, items, door and boss bits), so its states are never a
  tape. The fast core has no `assign`; only `RoomGym` adds one. Keep it that way.
- Copy the live solution bank with sqlite's `backup()`, not `cp`: recent rows sit in the WAL.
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
  or Grapple selected, so the slice's first X fires the wrong weapon. OR Item Cancel (Y, index 1) into one frame; timing stays
  identical. It does nothing while input is ignored (door, elevator ride:
  row 313 needs frame 460, not 0).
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
- No hard LOC cap: organize by cohesion and single ownership, not line count
  (`CODING_STANDARDS.md`). Prune dead code or fold into the owner instead of
  golfing or minting fake siblings. Where files go: `docs/ARCHITECTURE.md`.
