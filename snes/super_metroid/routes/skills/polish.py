"""Local 1-frame trajectory polisher for any room action tape.

Given a working action tape that starts at ``start`` and settles in ``dest``,
:func:`polish_room_tape` shaves frames without breaking resources or items:

1. **Shoulder-alternation pass** (milliseconds): tries replacing contiguous
   ``R+B`` / ``L+B`` dashes with frame-alternating ``+l`` (SNES L-shoulder arm
   pump) and trimming 1..6 frames off the run end while verifying the full
   suffix still settles in ``dest``.
2. **Windowed 1-frame refinement pass**: slides short windows ``[i, j]`` along
   the tape, runs a small ``chunk=1`` beam search with ``with_pumps`` chords
   from checkpoint ``i`` to match or surpass checkpoint ``j`` in strictly fewer
   frames, and accepts a replacement only when the full spliced tape settles
   earlier in ``dest`` with no loss of energy, ammo, or items.

Read-only RAM + save/restore lookahead only; never writes RAM.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np

from super_metroid.routes.skills.beam import BeamSpec, _row_mask, _u16, _wram, beam_search, with_pumps

# SNES-12 button indices: B=0, LEFT=6, RIGHT=7, L=10, R=11
_IDX_B, _IDX_LEFT, _IDX_RIGHT, _IDX_L, _IDX_R = 0, 6, 7, 10, 11

DEFAULT_POLISH_CHORDS = with_pumps((
    "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A",
    "D", "U", "X", "L+B+X", "R+B+X", "L+B+A+X", "R+B+A+X", "D+A",
))


@dataclass(frozen=True)
class RoomEval:
    frames: int
    door_frames: int
    energy: int
    ammo: tuple[int, int, int]
    items: int
    beams: int


def _snapshot_metrics(env: Any) -> tuple[int, tuple[int, int, int], int, int]:
    ram = _wram(env)
    energy = _u16(ram, 0x09C2)
    ammo = (_u16(ram, 0x09C6), _u16(ram, 0x09CA), _u16(ram, 0x09CE))
    return energy, ammo, _u16(ram, 0x09A4), _u16(ram, 0x09A8)


def evaluate_room_tape(
    env: Any, start: bytes, actions: np.ndarray, dest: int, *, settle_frames: int = 340,
) -> RoomEval | None:
    """Replay ``actions`` from ``start`` and measure settled arrival in ``dest``."""
    em = env.em
    em.set_state(start)
    fast_step = getattr(em, "step_mask", None)
    door_at = len(actions)
    for idx, act in enumerate(actions):
        if fast_step is not None:
            fast_step(_row_mask(act))
        else:
            em.set_button_mask(act, 0)
            em.step()
        ram = _wram(env)
        gs, room = _u16(ram, 0x0998), _u16(ram, 0x079B)
        if gs == 8 and room == dest:
            e, ammo, items, beams = _snapshot_metrics(env)
            return RoomEval(idx + 1, min(door_at, idx + 1), e, ammo, items, beams)
        if gs == 8 and _u16(ram, 0x09C2) == 0:
            return None
        if door_at == len(actions) and gs in (9, 10, 11):
            door_at = idx + 1
    idle = np.zeros(12, dtype=np.int8)
    for k in range(1, settle_frames + 1):
        if fast_step is not None:
            fast_step(0)
        else:
            em.set_button_mask(idle, 0)
            em.step()
        ram = _wram(env)
        if _u16(ram, 0x0998) == 8 and _u16(ram, 0x079B) == dest:
            e, ammo, items, beams = _snapshot_metrics(env)
            return RoomEval(len(actions) + k, door_at, e, ammo, items, beams)
    return None


def _meets_contract(cand: RoomEval, base: RoomEval, *, allow_damage: int = 0) -> bool:
    return (
        cand.frames < base.frames
        and cand.energy >= base.energy - allow_damage
        and all(c >= b for c, b in zip(cand.ammo, base.ammo))
        and (cand.items & base.items) == base.items
        and (cand.beams & base.beams) == base.beams
    )


def _dash_runs(actions: np.ndarray, min_len: int = 6) -> list[tuple[int, int]]:
    """Contiguous slices holding B+LEFT or B+RIGHT without shoulder already pressed."""
    runs: list[tuple[int, int]] = []
    n, i = len(actions), 0
    while i < n:
        r = actions[i]
        dash = bool(r[_IDX_B]) and (bool(r[_IDX_LEFT]) ^ bool(r[_IDX_RIGHT])) and not (r[_IDX_L] or r[_IDX_R])
        if not dash:
            i += 1
            continue
        j = i + 1
        while j < n and np.array_equal(actions[j], r):
            j += 1
        if j - i >= min_len:
            runs.append((i, j))
        i = j
    return runs


def _pump_pass(
    env: Any, start: bytes, actions: np.ndarray, dest: int, base: RoomEval, *, allow_damage: int = 0,
) -> tuple[np.ndarray, RoomEval]:
    """Try arm-pump shoulder alternation + 0..6f run trims on every straight dash."""
    seq = actions.copy()
    best = base
    for i, j in reversed(_dash_runs(seq)):
        if j > best.door_frames:
            continue
        improved = False
        for phase in (0, 1):
            pumped = seq[i:j].copy()
            pumped[phase::2, _IDX_L] = 1
            for trim in range(min(8, j - i - 2), -1, -1):
                seg = pumped[: len(pumped) - trim]
                trial = np.concatenate([seq[:i], seg, seq[j:]])
                got = evaluate_room_tape(env, start, trial, dest)
                if got is not None and _meets_contract(got, best, allow_damage=allow_damage):
                    seq = trial[: got.frames]
                    best = got
                    improved = True
                    break
            if improved:
                break
    return seq, best


def _trace_checkpoints(env: Any, start: bytes, actions: np.ndarray, stride: int) -> list[tuple[int, bytes, int, int, int]]:
    """Sample ``(frame, state_blob, x, y, room)`` every ``stride`` frames along ``actions``."""
    env.em.set_state(start)
    env.data.update_ram()
    out: list[tuple[int, bytes, int, int, int]] = []
    for f in range(len(actions)):
        if f % stride == 0:
            ram = _wram(env)
            gs = _u16(ram, 0x0998)
            if gs == 8:
                out.append((f, env.em.get_state(), _u16(ram, 0x0AF6), _u16(ram, 0x0AFA), _u16(ram, 0x079B)))
        env.em.set_button_mask(actions[f], 0)
        env.em.step()
    return out


def polish_room_tape(
    env: Any,
    start: bytes,
    actions: np.ndarray,
    dest: int,
    *,
    window_frames: int = 30,
    stride: int = 15,
    width: int = 48,
    chords: Sequence[str] = DEFAULT_POLISH_CHORDS,
    allow_damage: int = 0,
    run_window_pass: bool = True,
) -> tuple[np.ndarray, RoomEval]:
    """Polish ``actions`` from ``start`` into ``dest``; returns ``(best_actions, eval)``."""
    seq = np.asarray(actions, dtype=np.int8).copy()
    base = evaluate_room_tape(env, start, seq, dest)
    if base is None:
        raise ValueError(f"polish_room_tape: input tape did not settle in 0x{dest:04X}")
    seq = seq[: base.frames]
    seq, best = _pump_pass(env, start, seq, dest, base, allow_damage=allow_damage)
    if not run_window_pass:
        env.em.set_state(start)
        env.data.update_ram()
        return seq, best

    cps = _trace_checkpoints(env, start, seq[: best.door_frames], stride)
    span = max(1, window_frames // stride)
    # Walk windows from end to start so accepted shortenings never shift earlier checkpoint indices.
    for idx in range(len(cps) - span - 1, -1, -1):
        f0, blob0, x0, y0, room0 = cps[idx]
        f1, _blob1, x1, y1, room1 = cps[idx + span]
        if room0 != room1 or f1 - f0 < 8:
            continue
        guide = tuple((cps[k][2], cps[k][3]) for k in range(idx, idx + span + 1))
        spec = BeamSpec(
            room=room0,
            guide=guide,
            chords=tuple(chords),
            goal_x=(x1 - 4, x1 + 4),
            goal_y=(y1 - 4, y1 + 4),
            goal="region",
            chunk=1,
            width=width,
            per_cell=16,
            tube=48.0,
            max_frames=f1 - f0 - 1,
            extra_frames=1,
            no_damage=(allow_damage == 0),
        )
        hits = beam_search(blob0, spec, keep=4)
        for hit in hits:
            if hit.frames >= f1 - f0:
                continue
            trial = np.concatenate([seq[:f0], hit.actions, seq[f1:]])
            got = evaluate_room_tape(env, start, trial, dest)
            if got is not None and _meets_contract(got, best, allow_damage=allow_damage):
                seq = trial[: got.frames]
                best = got
                break
    env.em.set_state(start)
    env.data.update_ram()
    return seq, best


__all__ = ["DEFAULT_POLISH_CHORDS", "RoomEval", "evaluate_room_tape", "polish_room_tape"]
