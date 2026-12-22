"""Clean tape guards and the power-on proof.

``replay_tape_chain`` replays a stem's buttons from power-on with every state
load and RAM write blocked, and checks each row's room crossing against the
stem's report. ``route_policy.build_policy_chain`` (``policy build`` and
``bank assemble``) builds a tape and proves it here. The guards and sessions
below are what route runners and the bank chain share.

The human-tape board search that used to live here (``splice chain``) and the
Scaffold candidate assembler were deleted 2026-12-16: every route now runs as a
row bank (``splice/bank.py``). Git history restores them.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, NoReturn, Sequence

_LOAD_NAMES = ("load", "load_state", "load_state_data", "restore_state", "set_state")


@dataclass(frozen=True)
class AssemblyHop:
    """SpineHop-shaped play row. play_hops only needs these fields."""

    hop_id: str
    play: Callable[[Any], Any]
    from_room: int
    to_room: int
    room_label: str
    tip_id: str
    use_transition_split: bool = False
    after: Callable[..., None] | None = None
    leave: Any = None


class AssembleError(RuntimeError):
    """A Clean playback tried to load a state mid-run; ``code`` and ``details`` say where."""

    def __init__(self, message: str, *, code: str = "assemble.invalid", details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code, self.details = str(code), dict(details or {})


def _fail(message: str, code: str, **details: Any) -> NoReturn:
    raise AssembleError(message, code=code, details=details)


def _guard_loads(session: Any, counter: list[int] | None = None) -> Callable[[], None]:
    """Block env/session save-state loads for the duration of play_hops."""

    patched: list[tuple[Any, str, Any]] = []

    def blocked(method: str) -> Callable[..., Any]:
        def _blocked(*args: Any, **kwargs: Any) -> Any:
            if counter is not None:
                counter[0] += 1
            _fail(
                "assemble never loads a room state during the active assembly",
                "assemble.load",
                method=method,
            )

        return _blocked

    env = getattr(session, "env", None)
    targets = [session, env]
    if env is not None:
        targets.append(getattr(env, "em", None))
        targets.append(getattr(env, "unwrapped", None))
        targets.append(getattr(env, "data", None))
    seen: set[int] = set()
    for obj in targets:
        if obj is None:
            continue
        ident = id(obj)
        if ident in seen:
            continue
        seen.add(ident)
        for name in _LOAD_NAMES:
            fn = getattr(obj, name, None)
            if not callable(fn):
                continue
            try:
                setattr(obj, name, blocked(name))
            except (AttributeError, TypeError):
                for pobj, pname, orig in patched:
                    try:
                        setattr(pobj, pname, orig)
                    except (AttributeError, TypeError):
                        continue
                _fail(
                    "assemble cannot shadow mid-run state load",
                    "assemble.load",
                    method=name,
                )
            patched.append((obj, name, fn))

    def restore() -> None:
        for obj, name, orig in patched:
            try:
                setattr(obj, name, orig)
            except (AttributeError, TypeError):
                continue

    return restore


def _guard_writes(env: Any, counter: list[int] | None = None) -> Callable[[], None]:
    """Reject external RAM writes; the core can still advance RAM normally."""
    patched, data = [], env.data

    def blocked(*args: Any, **kwargs: Any) -> NoReturn:
        if counter is not None:
            counter[0] += 1
        raise RuntimeError("Clean tape playback forbids RAM writes")

    class ReadOnlyMemory:
        assign = staticmethod(blocked)

        @property
        def blocks(self) -> Any:
            return {key: memoryview(block).toreadonly() for key, block in data.memory.blocks.items()}

        def __getattr__(self, name: str) -> Any:
            return getattr(data.memory, name)

    class ReadOnlyData:
        memory = ReadOnlyMemory()
        set_value = staticmethod(blocked)

        def __getattr__(self, name: str) -> Any:
            return getattr(data, name)

    # GameData.memory and Memory.assign are read-only pybind attributes.
    env.data = ReadOnlyData()
    for obj, name in ((env, "set_value"), (env, "set_ram"), (env.em, "set_ram")):
        original = getattr(obj, name, None)
        if callable(original):
            setattr(obj, name, blocked)
            patched.append((obj, name, original))

    def restore() -> None:
        for obj, name, original in patched:
            setattr(obj, name, original)
        env.data = data

    return restore


def _chain_session(env: Any) -> Any:
    from super_metroid.assist import UnlimitedAmmoAssist
    from super_metroid.progression import EARLY_GAME_GRAPH
    from super_metroid.routes.runtime import RouteSession

    return RouteSession(
        env, writer=None, assist=UnlimitedAmmoAssist(enabled=False), graph=EARLY_GAME_GRAPH
    )


def _same_chain_state(actual: Mapping[str, Any], expected: Mapping[str, Any]) -> bool:
    import json

    # Dataclass tuples become lists in JSON artifacts.
    return json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)


def _chain_rows(board: Path) -> list[dict[str, Any]]:
    """Keep board row numbers stable, excluding boot garbage and stale live rows."""
    import json

    return [
        dict(hop, row=index)
        for index, hop in enumerate(json.loads(board.read_text())["hops"])
        if (hop["segment"] != "live" or "source_start" in hop) and int(hop["room"], 16) != 0x5555
    ]


def _chain_body(row: Mapping[str, Any], cache: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    """Trace F describes the state *after* input F: resume with F+1.

    Include the original door inputs through the successor's settled frame.
    Idling through that interval changes door momentum and breaks chaining.
    Segment-final rows retain their item-collection/tail inputs.
    """
    import hashlib
    import numpy as np
    from super_metroid.human_tape.hops import load_room_hops, load_task_json
    from super_metroid.paths import GAME_DIR

    path = Path(row["tape"])
    if not path.is_absolute():
        path = GAME_DIR / path
    key = str(path)
    if key not in cache:
        data = load_task_json(path)
        cache[key] = (data, load_room_hops(task_data=data), np.asarray(data["frames"], dtype=np.int8), hashlib.sha256(path.read_bytes()).hexdigest())
    data, hops, frames, digest = cache[key]
    index = int(row["hop_index"])
    hop = hops[index]
    if int(hop["room_id"]) != int(row["room"], 16):
        raise ValueError(f"board row {row['row']} does not match its tape slice")
    start = int(hop["start_index"]) + 1
    if int(row["room"], 16) == 0:
        start = 0  # Power-on includes the two boot-garbage samples.
    end = int(hops[index + 1]["start_index"]) if index + 1 < len(hops) else len(frames) - 1
    final = data["trace"][end]
    start = int(row.get("source_start", start))
    end = int(row.get("source_end", end))
    if not 0 <= start <= end < len(frames):
        raise ValueError(f"invalid source bounds for board row {row['row']}: {start}..{end}")
    final = data["trace"][end]
    reference = [dict(sample, action=frames[i + 1]) for i, sample in enumerate(data["trace"][start - 1 : min(end, start + 95)], start=start - 1)] if start else []
    return frames[start : end + 1], dict(final, source_start=start, source_end=end, source_sha256=digest, reference=reference)


def _chain_controller(env: Any, row: Mapping[str, Any]) -> tuple[Any, int] | None:
    """Existing room owners supply searched or reactive button candidates."""
    import importlib

    room, to_room, controller = int(row["room"], 16), row.get("to_room"), row.get("controller_id")
    owners = {
        (0x9804, "0x9879", False): ("super_metroid.combat.bomb_torizo", "play_clean_bomb_torizo_leave"),
        (0x9D19, "0x9D9C", False): ("super_metroid.routes.rooms.brinstar.big_pink", "play_clean_big_pink_leave"),
        (0x9DC7, "0x9B5B", False): ("super_metroid.routes.rooms.brinstar.spore_spawn", "play_clean_spore_spawn_leave"),
        (0xA447, "0xA408", False): ("super_metroid.routes.rooms.spazer.collect", "play_spazer_return_to_below"),
        (0xA59F, "0xA6E2", False): ("super_metroid.combat.kraid", "play_kraid_adaptive_kill"),
        (0xA6E2, None, True): ("super_metroid.combat.kraid", "play_varia_collect"),
        (0xA6E2, "0xA59F", False): ("super_metroid.routes.rooms.kraid.varia_return", "play_varia_to_kraid"),
        (0xA59F, "0xA56B", False): ("super_metroid.routes.rooms.kraid.varia_return", "play_kraid_to_eye_return"),
        (0xDA60, "0xD9AA", False): ("super_metroid.combat.draygon", "play_clean_draygon_leave"),
    }
    by_id = {
        "moat_cross": ("super_metroid.routes.rooms.wrecked_ship.moat", "play_moat_cross"),
        "west_ocean_to_ws": ("super_metroid.routes.rooms.wrecked_ship.west_ocean", "play_west_ocean_over_ocean_spark"),
    }
    spec = owners.get((room, to_room, bool(row.get("continuation")))) or by_id.get(controller or "")
    if spec is None:
        return None
    play = getattr(importlib.import_module(spec[0]), spec[1])
    return _record_chain_controller(env, play)


def _record_chain_controller(
    env: Any, play: Callable[[Any], Any], *, allow_zero_energy: bool = False,
) -> tuple[Any, int]:
    import numpy as np
    from super_metroid.ram import GameplayPhase, parse_env_state

    actions = []

    class CandidateSession:
        def __init__(self) -> None:
            self.env, self.frame, self.state = env, 0, parse_env_state(env, mode="nav")

        def step(self, action: Any, reason: str = "") -> Any:
            env.step(action)
            self.frame += 1
            self.state = parse_env_state(env, mode="nav")
            actions.append(np.asarray(action, dtype=np.int8).copy())
            if self.state.phase is GameplayPhase.DEATH_OR_GAME_OVER or (
                not allow_zero_energy and self.state.game_state == 8 and self.state.health <= 0
            ):
                raise RuntimeError("controller candidate died")
            return self.state

    result = play(CandidateSession())
    search = getattr(result, "fight", None)
    restores = int(getattr(search, "rollout_restores", 0))
    return np.asarray(actions, dtype=np.int8), restores


def _row_crossing_matches(
    row: Mapping[str, Any],
    observed: Sequence[Mapping[str, Any]],
    source: int,
    target: int,
) -> tuple[bool, bool]:
    """Return (matches, is_detour) for one ledger row's observed room transitions."""
    expected = source != 0 and (source != target or "door_on_exit" in row)
    if "leg_index" in row:
        if not expected:
            return not observed, bool(observed)
        allowed = {int(room, 16) for room in row.get("allowed_detour_rooms", ())}
        if allowed and observed:
            chained = (
                observed[0]["source_room_id"] == source
                and observed[-1]["target_room_id"] == target
                and all(
                    observed[i]["target_room_id"] == observed[i + 1]["source_room_id"]
                    and observed[i]["target_room_id"] in ({source} | allowed)
                    for i in range(len(observed) - 1)
                )
            )
            return chained, len(observed) > 1
        return (
            len(observed) == 1
            and (observed[0]["source_room_id"], observed[0]["target_room_id"]) == (source, target),
            len(observed) > 1,
        )
    if not expected:
        return True, len(observed) > 0
    if any(t["source_room_id"] == source and t["target_room_id"] == target for t in observed):
        return True, len(observed) > 1
    span = row.get("replaced_rows")
    multi_span = (
        isinstance(span, (list, tuple)) and len(span) == 2 and int(span[1]) > int(span[0])
    )
    if (
        multi_span
        and observed
        and observed[0]["source_room_id"] == source
        and observed[-1]["target_room_id"] == target
        and all(
            observed[i]["target_room_id"] == observed[i + 1]["source_room_id"]
            for i in range(len(observed) - 1)
        )
    ):
        max_hops = int(span[1]) - int(span[0]) + 1
        return True, len(observed) > max_hops
    return False, len(observed) > 1


def replay_tape_chain(*, stem: Path) -> dict[str, Any]:
    """Independent buttons-only power-on replay with load/write APIs blocked."""
    import hashlib
    import json
    import numpy as np
    from super_metroid.dev.common import endpoint_digest, make_dev_env, tape_backend
    from super_metroid.ram import GameplayPhase, credits_complete, parse_env_state
    from super_metroid.routes.leg_plan import check_leg_leave
    from super_metroid.routes.tips import play_hops

    report = json.loads(stem.with_suffix(".json").read_text())
    backend = tape_backend(report)
    from super_metroid.paths import SHARED_ROM, VANILLA_ROM_SHA1
    rom_bytes = SHARED_ROM.read_bytes()
    rom_sha1, rom_digest = hashlib.sha1(rom_bytes).hexdigest(), hashlib.sha256(rom_bytes).hexdigest()
    rom_vanilla = rom_sha1 == VANILLA_ROM_SHA1
    if not rom_vanilla:
        raise ValueError(f"Clean replay requires vanilla ROM ({VANILLA_ROM_SHA1}), got {rom_sha1}")
    if report.get("rom_sha256", rom_digest) != rom_digest or report.get("rom_sha1", rom_sha1) != rom_sha1:
        raise ValueError("master tape belongs to a different ROM")
    actions = np.load(stem.with_suffix(".npz"))["actions"]
    if actions.ndim != 2 or actions.shape[1] != 12 or not np.isin(actions, [0, 1]).all():
        raise ValueError("master tape must contain binary SNES-12 actions")
    if hashlib.sha256(actions.tobytes()).hexdigest() != report["tape_sha256"]:
        raise ValueError("master tape digest mismatch")
    env = make_dev_env(backend=backend)
    env.reset()
    session = _chain_session(env)
    core, load_attempts, write_attempts = env.em, [0], [0]

    class ReplayCore:
        def __getattr__(self, name: str) -> Any:
            if name in _LOAD_NAMES:
                def blocked(*args: Any, **kwargs: Any) -> NoReturn:
                    load_attempts[0] += 1
                    raise RuntimeError("Clean replay forbids state loads")
                return blocked
            return getattr(core, name)

    env.em = ReplayCore()
    restore_writes = _guard_writes(env, write_attempts)
    restore_loads = _guard_loads(session, load_attempts)
    deaths = offset = 0
    splits, detour_rows = [], []
    leaves_match = crossings_match = True
    transitions: list[dict[str, int | None]] = []

    def step(action: Any, label: str, row_number: int | None, self_door: int | None = None) -> None:
        nonlocal deaths
        previous = session.state
        state = session.step(action, label)
        deaths += int(state.phase is GameplayPhase.DEATH_OR_GAME_OVER)
        changed_rooms = previous.room_id != state.room_id and previous.room_id not in {0, 0x5555}
        returned_to_same_room = (
            self_door is not None and previous.room_id == state.room_id
            and previous.phase is GameplayPhase.ROOM_TRANSITION
            and state.phase is GameplayPhase.ORDINARY_GAMEPLAY
            and state.door_def_ptr == self_door
        )
        if changed_rooms or returned_to_same_room:
            transitions.append({
                "row": row_number, "frame": session.frame,
                "source_room_id": previous.room_id, "target_room_id": state.room_id,
            })

    try:
        for row in report["rows"]:
            count, source = int(row["frames"]), int(row["room"], 16)
            target, row_number = int(row.get("to_room") or row["room"], 16), row["row"]
            leaves_match &= source == 0 or session.state.room_id == source
            transition_start, label = len(transitions), f"proof:{row_number}"
            self_door = None
            if source == target and "door_on_exit" in row:
                self_door = int(row["door_on_exit"], 16)
                leaves_match &= session.state.door_def_ptr != self_door

            def play(_live: Any) -> None:
                for action in actions[offset : offset + count]:
                    step(action, label, row_number, self_door)

            play_hops(session, splits, [AssemblyHop(str(row["row"]), play, session.state.room_id, target, row["name"], str(row["row"]))])
            observed = transitions[transition_start:]
            row_ok, is_detour = _row_crossing_matches(row, observed, source, target)
            crossings_match &= row_ok
            if is_detour:
                detour_rows.append(row_number)
            state = session.state
            settled = state.game_state == 8 and not state.door_transition
            if row.get("goal_phase") == "ending_or_credits":
                settled = state.phase.value == "ending_or_credits"
            leaves_match &= settled and (state.health > 0 or row.get("allow_zero_energy_on_exit", False))
            leaves_match &= (state.health, state.samus_x, state.samus_y) == (row["energy"], row["leave_x"], row["leave_y"])
            if "loadout_on_exit" in row:
                leaves_match &= not check_leg_leave(row, state)
            offset += count
        tail_count = int(report.get("credits_tail_frames", 0))
        rows = report["rows"]
        entered_ending = bool(rows and rows[-1].get("goal_phase") == "ending_or_credits")
        if tail_count < 0 or offset + tail_count != len(actions) or (tail_count and not entered_ending):
            raise ValueError("master tape credits tail does not match its ledger")
        for action in actions[offset:]:
            step(action, "proof:credits", None)
        complete = entered_ending and credits_complete(env)
        credits_match = complete == bool(report.get("credits_complete", False))
        final = parse_env_state(env, frame=session.frame) if report.get("state_parse") == "full_bank7e" else session.state
        matches = _same_chain_state(final.to_dict(), report["final_state"])
        core_digest = endpoint_digest(env)
        core_matches = core_digest == report["endpoint_sha256"]
        prior_transitions = (report.get("proof") or {}).get("transitions")
        timeline_matches = prior_transitions is None or prior_transitions == transitions
        return {
            "success": (
                matches and leaves_match and crossings_match and timeline_matches
                and not deaths and credits_match and (not tail_count or complete)
                and rom_vanilla and load_attempts[0] == 0 and write_attempts[0] == 0
            ),
            "backend": backend,
            "start_state": "power_on/retro.State.NONE" if backend == "snes9x" else f"power_on/{backend}",
            "rom_sha1": rom_sha1, "rom_vanilla": rom_vanilla,
            "state_loads": load_attempts[0], "ram_writes": write_attempts[0],
            "deaths": deaths, "total_frames": session.frame,
            "last_row": report["rows"][-1]["row"] if report["rows"] else None,
            "rooms_cleared": report["rooms_cleared"], "endpoint_matches": matches,
            "all_leaves_match": bool(leaves_match), "credits_complete": complete,
            "all_planned_crossings_match": crossings_match,
            "transition_timeline_matches": timeline_matches,
            "observed_transition_count": len(transitions), "detour_rows": detour_rows,
            "transitions": transitions,
            "credits_tail_frames": tail_count,
            "comparison": "vanilla ROM SHA-1, planned crossings, settled leaves, final game-state fields, and terminal credits when present",
            "core_snapshot_matches": core_matches, "core_snapshot_sha256": core_digest,
            "final_state": final.to_dict(),
        }
    finally:
        restore_loads()
        restore_writes()
        env.em = core
        env.close()
