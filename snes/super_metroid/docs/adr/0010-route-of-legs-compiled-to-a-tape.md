# 0010 — The route is a list of legs; the tape is compiled output

## Status

Accepted 2026-11-27. Supersedes the row-delta habit described below; the
proof gates (guarded replay, independent audit) are unchanged.

## Context

Every speed version since V5 was built as a *delta*: a route profile listing
only the rows it changed, layered on an older stem's **buttons** (the source
tape). After eleven versions:

- The route of a version is scattered over 4–6 profiles and stems, half of
  them in gitignored `recordings/` folders with their own HANDOFF.md.
- Rows are numbered by the 2025 human tape. Skipping Spazer, a Save Room or
  a detour turns into "replace rows 48–60 with one skill"; a randomizer or a
  "go to X" request has no row numbers at all.
- Rows nobody re-ran are frozen buttons. Any upstream gain shifts RNG, energy
  or position, the first frozen row downstream stops joining, and the build
  STOPs there. Each saved second buys a repair session.
- Skills are hand-tuned scripts (phase timers, magic coordinates). The r111
  Business Center skill is 400 lines and takes 3,786f where the human took
  596f, because it climbs to the elevator and drops back.
- Search already beat hand-tuning three times (V8 First Missiles beam,
  Phantoon fight beam, V9 Ridley rollout) but each lived in its own folder.

## Decision

1. **A leg is one room crossing**: room, entry, exit (door or objective),
   entry/exit contracts. Row numbers stay as KPDR labels only.
2. **One flat route file names every leg's executor**:
   `policies/route_profiles/v10_mainline.json`. Experiments copy it and
   toggle; promotion replaces a leg in it. `splice policy flatten` recovers
   the executors that built any audited stem (the ledger records them), so no
   history is lost.
3. **Executors, best first**: a reactive Skill; a **beam** leg (search from
   the live snapshot along a guide line — `routes/skills/beam.py`); frozen
   buttons (override/tape, retimed) only as the last resort. Guides are data
   (a human, TAS or previous-version trace), not code.
4. **Build = compile.** `splice policy build` turns the route into a master
   tape from power-on. Acceptance stays: guarded replay, independent vanilla
   audit, and now a video from the same audit run (`--video`).
5. **Speed = per-leg A/B with the successor's cost**, from the real
   predecessor leave: `frames(leg) + frames(next leg)`, resources as a floor.
   Polishing a leg means more search (wider beam, finer chords, TAS guide), not
   more constants.
6. **Rando, voice and pick-up-anywhere use the same legs.** A navigator turns a
   goal into legs on the room graph; executors already start from live state.
   This is later work; the leg identity (room + doors, not row) is what makes
   it possible.

## Consequences

- Frozen buttons downstream of a change are the main source of breakage;
  count them (`tape_dependencies` in every build report) and replace them with
  beam legs first.
- Next build-side step: per-leg executor fallback (skill → beam → retimed
  tape) instead of STOP, then a leg cache keyed by entry snapshot.
- Hand-written controllers remain where they are better (bosses, door tech),
  but a new movement leg starts as a beam leg with a guide.
- Beam legs cost minutes of CPU per build (32 cores); that is cheaper than a
  session of hand-tuning, and the cost is paid only when the leg's entry
  changes.
