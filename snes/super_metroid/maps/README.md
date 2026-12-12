# Super Metroid map assets

- `morph_graph.json` is generated from the typed, accepted graph in
  `super_metroid.progression`.
- `bombs_graph.json` extends that accepted graph through both
  early Missile expansions, the return climb, Bombs, Bomb Torizo, and the
  natural boss-room exit.
- `spore_graph.json` extends the accepted typed graph through
  Terminator, Green Brinstar, Spore Spawn, and the natural post-boss exit.
- `post_torizo_to_spore_spawn_plan.json` is an ability-aware, pre-calculated
  route from the external `super_metroid_editor` navigation export. Its source
  hashes and its explicit missing-direction patch are embedded in the file.
  It is planning input, not continuous-run evidence.
- `full_room_graph.json` merges reference physical topology with editor
  geometry for all 262 editor rooms. It contains 300 physical connections,
  583 directed traversals, and a 23-anchor full-game research sequence.
- `room_problems.json` assigns one canonical development problem to every
  editor room, including entry/exit endpoints, capability gates, static
  collision waypoints, queues, and expected practice artifacts.
- `maprando_room_catalog.json` / `maprando_room_names.json` — Map Rando /
  sm-json-data canonical room names (261 rooms). Rebuild:
  `uv run python snes/super_metroid/scripts/export/maprando_catalog.py`
  (see `docs/RUN_TIMING_AND_SKILL_BANK.md`).
- `maprando_tech_catalog.json` — full Map Rando tech tree (~242 skills) with
  difficulty tiers + bot builder status. Rebuild:
  `uv run python snes/super_metroid/scripts/export/maprando_tech_catalog.py --summary --builders`
  (see `docs/TECH_TREE.md`).
- `legacy/world_map.json` is the previous project's room-name/ID catalog.
- `legacy/full_game_route.json` is an unverified objective-level full-game
  research route.
- `legacy/*.png` are prior area composites and local room references.

Regenerate the accepted graph with:

```bash
uv run python snes/super_metroid/scripts/export/progression_map.py
```

The default export is the latest accepted `spore_graph.json`.
Pass `--graph bombs` or `--graph morph` to regenerate
an earlier prefix artifact.

Re-import reference maps with:

```bash
uv run python snes/super_metroid/scripts/import_legacy_assets.py
```

Reference maps do not become verified navigation edges merely by being
present. Promote connections only after a continuous run observes the door
transition and required capabilities.

## Full-size visual references

The following local, gitignored images provide whole-map context while
developing room controllers:

| File | Dimensions | SHA-256 | Source |
|------|------------|---------|--------|
| `reference/scripterswar_zebes_tiles_full.png` | 16384×16384 | `95454764fe32ab0dd45c65a9961edc8fe3b8db24e8371d70a85aa94977d4380b` | [ScriptersWar interactive map](https://scripterswar.com/SuperMetroid/map), reconstructed from its 32×32 full-resolution tile set |
| `reference/snesmaps_zebes_full.png` | 16896×14336 | `114479f4b8c3d5dc60170f1ab8c61fc99ccaff59b784af063d239fa4fd477f9d` | [SNESMaps Zebes map](https://www.snesmaps.com/maps/SuperMetroid/SuperMetroidMapZebes.html) |

These are visual planning references only. They do not establish controller or
continuous-route evidence.

## Interactive path map (pixel-aligned CoG)

**Area basemaps** (`maps/legacy/crateria.png`, …) — not the ScriptersWar full
montage. `mapX`/`mapY` are **per-area**; global raw map squares do not line up
with the full website image.

```text
area_x = (mapX - area_min_map_x) * 256 + samus_x
area_y = (mapY - area_min_map_y) * 256 + samus_y
```

Polylines are **same-room + short step only** (default max 48 px). No
straight lines across doors or the map. Continuous tip JSON is markers only.

```bash
uv run python -m super_metroid.map_viewer serve --open --export-defaults

# Dense human CoG (recommended demo)
uv run python -m super_metroid.map_viewer export-path \
  tasks/parlor_left_human.json --id parlor_human

# Dense TAS series
uv run python -m super_metroid.map_viewer export-path \
  recordings/tas_import/resync_zebes_rooms --stride 2 --id resync_zebes
```

Generated assets: `maps/viewer/` (area PNGs, geojson, paths). UI package:
`super_metroid/map_viewer/`.

### Full Zebes atlas

The atlas shows all six Zebes regions, a Ceres Station inset, and full
trajectories for PRKD v3 and the published Sniq Any% and 100% movies. PRKD v3
ends at the ship launch. The TAS traces end at their published movie
endpoints in Landing Site. SMEDIT supplies the area artwork. The room
origins and occupied screens in `atlas_geometry.json` come from
[MapRandomizer's vanilla layout](https://github.com/blkerby/MapRandomizer/tree/main/maps/vanilla)
and room geometry. Eastern Crateria shifts seven screens east to fit the
Wrecked Ship and align the Forgotten Highway elevator with Maridia.

To refresh the Clean tape overlay in place, reuse the native traces from the
atlas data.

```bash
atlas=snes/super_metroid/recordings/review/zebes_tas_map
uv run python -m super_metroid.map_viewer tas-map "$atlas/traces.json" \
  --tape speed_benchmarks/prkd_v3/prkd_v3_credits_clean --tape-label "PRKD v3" \
  --out "$atlas"
```

To rebuild the atlas from the original movies, stage the native replays in a
temporary directory.

```bash
(
export QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
game=snes/super_metroid
traces="$(mktemp -d)"
trap 'rm -rf -- "$traces"' EXIT
uv run python -m super_metroid.tas.replay --backend lsnes \
  --movie "$game/tas/ref/sniq_any_3653M.lsmv" --series-stride 1 \
  --out "$traces/sniq_any"
uv run python -m super_metroid.tas.replay --backend lsnes \
  --movie "$game/tas/ref/sniq_100_4010M.lsmv" --series-stride 1 \
  --out "$traces/sniq_100"
uv run python -m super_metroid.map_viewer tas-map "$traces/sniq_any" \
  --label "Sniq Any%" --base "$traces/sniq_100" --base-label "Sniq 100%" \
  --tape speed_benchmarks/prkd_v3/prkd_v3_credits_clean --tape-label "PRKD v3" \
  --out "$game/recordings/review/zebes_tas_map"
)
```

Open the generated `index.html` in a browser. Drag to pan, scroll or pinch
to zoom, and click a room to inspect it. The timeline plays each run's WRAM
center samples at the selected speed and shows source frame numbers. Matching
visits show the separation at equal time after room entry. The atlas skips
intro menus and starts at Ceres.

Open **Timing gaps** to rank the active run's slower passages against another
run. The list uses visits with the same previous room, next room, and
occurrence. Pick a gap to zoom to its room and reveal the room IDs and
half-open source frame window below the timeline. These frames follow the
room header changes. Use the settled frames in the splice route plan to cut
inputs for a skill trial.

### Route review through Red Tower

```bash
QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
  uv run python -m super_metroid.map_viewer route \
  speed_benchmarks/prkd_v3/prkd_v3_credits_clean --label "PRKD v3" \
  --base speed_benchmarks/prkd_v1/prkd_v1_credits_clean --base-label "PRKD v1" \
  --out snes/super_metroid/recordings/review/prkd_red_climb_map --video
```

Open the generated `index.html` directly in a browser. Pick a visit in the
sidebar, switch between room and area views, or scrub and step the synchronized
replay one frame at a time. The basemap fallback comes from the sibling
`snes_editor/super_metroid_rl/maps` directory. The default endpoint is the first
exit from Red Tower (`0xA253`), and `--stop-room` accepts a different room ID.

Visits use consecutive emulator frames with the same room ID. The time delta
compares visits with matching room, previous room, next room, and occurrence.
Peak separation is measured in room-local pixels at equal elapsed time from
room entry. It can reflect pace as well as trajectory shape. Changed visits
have a timing difference, at least 8 px of separation, or no matched visit.

For a video reference, use `--base-trace reference.json` in place of
`--base`. The generated `trace.json` shows the interchange schema
`super_metroid_room_trace_v1`. The importer reads its `run` object with
`label`, `source`, `fps`, `start`, exclusive `end`, and `visits`.
Each visit has a decimal ROM room ID in `room`, a zero-based `start` frame
index, and one entry per frame in `samples`. Each entry is `[x, y]` in native
room-local pixels or `null` for an unavailable center. Video timestamps should
be converted at the source's constant frame rate. Convert sprite centers from
screen pixels to room pixels using the camera origin and the editor's room
geometry before import. Preserve gaps and transition frames with `null`.

Regenerate the editor-backed Spore Spawn plan with:

```bash
uv run python snes/super_metroid/scripts/export/spore_spawn_plan.py
```

Override the editor export location with `--editor-nav` or the
`SUPER_METROID_EDITOR_NAV` environment variable. The planner normalizes editor
ability names, rejects unavailable capabilities, and keeps route patches
marked `planned`.

The accepted Spore run observed every planned suffix edge, but the planner
artifact deliberately remains `planned_not_continuous`. The report connects
the two evidence layers by hash: the editor data proposes a route; the typed
emulator transition timeline proves which doors the continuous run took.
The editor reference route's Early Supers commentary is advisory and stale for
this slice; the accepted path reaches Spore Spawn without collecting Supers.

Regenerate the full research graph and room catalog with:

```bash
uv run python snes/super_metroid/scripts/export/room_problems.py
```

The full graph uses the sibling editor export for geometry and the game-local,
gitignored [`vg-json-data/sm-json-data`](https://github.com/vg-json-data/sm-json-data)
clone at `refs/sm-json-data` for complete physical connections. The reference
clone is pinned locally at
`d49da689b2620aa1a4223ebf505d4b7791d88662`; update it deliberately when
regenerating topology. Both generated JSON files are local ROM-derived
planning artifacts. See
[ROUTE_KPDR.md](../docs/routes/ROUTE_KPDR.md) for the living route and
[STATUS.md](../docs/STATUS.md) for the verified tip.
