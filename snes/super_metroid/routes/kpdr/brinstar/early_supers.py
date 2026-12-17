"""Clean Main Shaft → Early Supers and Bridge Missile → Dachora.

The master arrives at the Main Shaft elevator with zero missiles. The upper
right door (``0x9BC8``) takes five, so this branch:

1. Follows the human descent to the first ledge, then snipes the three upper
   Zeelas. The drop an enemy leaves is rolled when it dies, so every shot
   timing is tried against the ROM and one whose drop is a missile (+2) is kept.
2. Collects each drop, walks to the door and shoots it open.

The mockball keeps running momentum under all three gates. A wall jump
reaches the shelf above the right chute, then Samus crosses to the tank
and returns via the Bridge Missile pack. ROM lookahead only selects
the Main Shaft farming inputs.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np

from super_metroid.ram import ADDR_MAX_RESERVE_HEALTH, SuperMetroidState
from super_metroid.routes.controller_common import fast_select_weapon, hold_until
from super_metroid.routes.kpdr.brinstar.big_pink import _IDLE, _Lab, _act, _u16
from super_metroid.routes.runtime import ControllerSession

ROOM_MAIN_SHAFT = 0x9AD9
ROOM_EARLY_SUPERS = 0x9BC8
ROOM_BRINSTAR_RESERVE = 0x9C07
ROOM_DACHORA = 0x9CB3

HUMAN_TAPE = "tasks/full_start_v1_segments/s6/tape.json"
HUMAN_SPAN = (7160, 8770)  # board row 39 slice of that tape
HUMAN_IDLE = 4  # the V6 build retimed this slice by four idle frames
LEDGE_FRAME = 600  # human frame on the first ledge, above the left-wall Zeela

_ZEELA = 0xDC7F
_MSG_FLYER_HP = 0x0F78 + 5 * 0x40 + 0x14  # Early Supers enemy slot 5 (0xD63F flyer) health
_ADDR_ENEMY0 = 0x0F78
_ADDR_PROJ_ID, _ADDR_PROJ_X, _ADDR_PROJ_Y, _ADDR_PROJ_LIST = 0x1997, 0x1A4B, 0x1A93, 0x1B47
_DROP_HEADER = 0xF345
_SPAWN_END = 0xED8D  # drop pointers below this are still the pop-in animation


def _human_slice() -> np.ndarray:
    """Board row 39's human buttons, shots kept: the Zeela fight needs them."""
    from super_metroid.human_tape.hops import load_task_json
    from super_metroid.paths import GAME_DIR

    data = load_task_json(GAME_DIR / HUMAN_TAPE)
    first, last = HUMAN_SPAN
    body = np.asarray(data["frames"], dtype=np.int8)[first : last + 1].copy()
    return np.concatenate([np.zeros((HUMAN_IDLE, 12), dtype=np.int8), body])


def zeelas(env: Any) -> list[tuple[int, int, int]]:
    """Live Zeelas as ``(x, y, hp)``."""
    ram = env.get_ram()
    out = []
    for slot in range(16):
        base = _ADDR_ENEMY0 + slot * 0x40
        if _u16(ram, base) == _ZEELA:
            out.append((_u16(ram, base + 2), _u16(ram, base + 6), _u16(ram, base + 0x14)))
    return out


def drops(env: Any) -> list[tuple[str, int, int]]:
    """Enemy drops as ``(kind, x, y)``; ``pop`` while the spawn animation plays."""
    ram = env.get_ram()
    out = []
    for slot in range(18):
        if _u16(ram, _ADDR_PROJ_ID + 2 * slot) != _DROP_HEADER:
            continue
        loop = _u16(ram, _ADDR_PROJ_LIST + 2 * slot)
        kind = ("pop" if loop < _SPAWN_END else "small" if loop < 0xEDA3 else "big" if loop < 0xEDB9
                else "missile" if loop < 0xEDCF else "other")
        out.append((kind, _u16(ram, _ADDR_PROJ_X + 2 * slot), _u16(ram, _ADDR_PROJ_Y + 2 * slot)))
    return out


_FAN: dict[str, Any] = {}


def _init_fan(backend: str, inherited_env: Any | None) -> None:
    """Create the selected emulator in the worker."""
    from super_metroid.dev.common import make_search_env

    if inherited_env is not None:
        inherited_env.close()
    env = make_search_env(backend=backend)
    env.reset()
    _FAN["lab"] = _Lab(env)


def _try_snipe(task: tuple[bytes, int, tuple[str, ...], int | None, int, int, int, int, int]) -> tuple[int, int] | None:
    """One (spot, aim, wait) row of the grid; returns ``(frames, delay)`` of its best kill."""
    base, alive, aim, spot, wait, settle, period, shots, limit = task
    lab = _FAN["lab"]
    held = [name for name in aim if name != "X"]
    best: tuple[int, int] | None = None
    for delay in range(12):
        lab.restore(base)
        health, killed, ready, frames, died_at = lab.health(), None, None, 0, None
        before = zeelas(lab.env)
        for frame in range(limit):
            if best is not None and frames >= best[0]:
                break
            state = lab.state()
            if ready is None and (spot is None or abs(state.samus_x - spot) <= 2):
                ready = frame
            k = -1 if ready is None else frame - ready - wait - delay
            if ready is None:
                action = _act("RIGHT" if state.samus_x < spot else "LEFT")
            elif k >= 0 and k % period == 0 and k < shots:
                action = _act(*held, "X")
            else:
                action = _act(*held) if held else _IDLE
            lab.env.step(action)
            frames += 1
            if lab.health() < health:
                break
            now = zeelas(lab.env)
            if killed is None and len(now) < alive:
                killed = frame
                hurt = min(before, key=lambda z: z[2])  # the one the shots wore down
                died_at = (hurt[0], hurt[1])
            before = now
            if killed is not None and frame >= killed + settle:
                # The new drop sits where the Zeela died; older drops are elsewhere.
                near = [kind for kind, x, y in drops(lab.env)
                        if died_at is not None and abs(x - died_at[0]) <= 24 and abs(y - died_at[1]) <= 40]
                if near == ["missile"]:
                    best = (killed + 1, delay)
                break
    return best


def _plan_for(lab: _Lab, base: bytes, aim: tuple[str, ...], spot: int | None, wait: int, delay: int,
              frames: int, period: int, shots: int) -> list[np.ndarray]:
    """Rebuild the button list of a winning try by replaying it on ``lab``."""
    held = [name for name in aim if name != "X"]
    lab.restore(base)
    plan, ready = [], None
    for frame in range(frames):
        state = lab.state()
        if ready is None and (spot is None or abs(state.samus_x - spot) <= 2):
            ready = frame
        k = -1 if ready is None else frame - ready - wait - delay
        if ready is None:
            action = _act("RIGHT" if state.samus_x < spot else "LEFT")
        elif k >= 0 and k % period == 0 and k < shots:
            action = _act(*held, "X")
        else:
            action = _act(*held) if held else _IDLE
        lab.env.step(action)
        plan.append(action)
    return plan


def _snipe(lab: _Lab, aims: list[tuple[str, ...]], waits: range, *,
           spots: tuple[int | None, ...] = (None,), settle: int = 40, period: int = 6,
           shots: int = 60, limit: int = 220, workers: int = 16) -> tuple[list[np.ndarray], dict[str, Any]] | None:
    """Fewest frames to kill one Zeela with a missile drop, never losing energy.

    Each try walks to ``spot`` (an x, or stays put), holds ``aim`` for ``wait``
    frames, then pulses X. The drop kind is rolled at the kill frame, so most
    (wait, delay) pairs give energy; the ones that give a missile are found by
    trying each on the ROM, a grid row per fork worker.
    """
    import multiprocessing
    from super_metroid.dev.common import state_backend, supports_fork

    base = lab.blob()
    backend = state_backend(base)
    can_fork = supports_fork(backend)
    context = multiprocessing.get_context("fork" if can_fork else "spawn")
    inherited = lab.env if can_fork else None
    alive = len(zeelas(lab.env))
    tasks = [(base, alive, aim, spot, wait, settle, period, shots, limit)
             for spot in spots for aim in aims for wait in waits]
    with context.Pool(workers, initializer=_init_fan, initargs=(backend, inherited)) as pool:
        results = pool.map(_try_snipe, tasks)
    winners = [(res[0], task, res[1]) for task, res in zip(tasks, results) if res is not None]
    if not winners:
        lab.restore(base)
        return None
    frames, task, delay = min(winners, key=lambda w: w[0])
    aim, spot, wait = task[2], task[3], task[4]
    plan = _plan_for(lab, base, aim, spot, wait, delay, frames, period, shots)
    lab.restore(base)
    return plan, {"spot": spot, "aim": aim, "wait": wait, "delay": delay}


def _collect(lab: _Lab, *, limit: int = 260) -> None:
    """Walk to the missile drop and jump for it; stop on the +2."""
    before = lab.state().missiles
    rise_left, prev_y, still = 0, None, 0
    for _ in range(limit):
        state = lab.state()
        if state.missiles > before:
            return
        spots = [(x, y) for kind, x, y in drops(lab.env) if kind in ("pop", "missile")]
        if not spots:
            raise RuntimeError("Main Shaft: the missile drop is gone")
        tx, ty = min(spots, key=lambda s: abs(s[0] - state.samus_x))
        dx, above = tx - state.samus_x, state.samus_y - ty
        still = still + 1 if state.samus_y == prev_y else 0
        prev_y = state.samus_y
        grounded = still >= 2
        names = []
        if abs(dx) > 3:
            names.append("RIGHT" if dx > 0 else "LEFT")
        if rise_left > 0:
            names.append("A")
            rise_left -= 1
        elif grounded and above > 14 and abs(dx) <= 16:
            names.append("A")
            rise_left = 22
        lab.commit([_act(*names) if names else _IDLE])
    raise RuntimeError("Main Shaft: missile drop was not collected")


def _macros() -> list[np.ndarray]:
    """Directional, run and jump holds a beam can chain four frames at a time."""
    out = []
    for direction in ((), ("LEFT",), ("RIGHT",)):
        for jump in ((), ("A",)):
            for run in ((), ("B",)):
                out.append(_act(*direction, *jump, *run) if (direction or jump or run) else _IDLE)
    return out


def _reach_drop(lab: _Lab, *, width: int = 20, chunk: int = 4, depth: int = 50) -> None:
    """Beam over movement macros until the live missile drop is picked up.

    For drops across a gap, where walking and one jump are not enough. Children
    that lose energy are dropped; the score is the distance to the drop.
    """
    base = lab.blob()
    before = lab.state().missiles
    macros = _macros()
    beam: list[tuple[float, bytes, list[np.ndarray]]] = [(0.0, base, [])]
    for _ in range(depth):
        kids, seen = [], set()
        for _, blob, path in beam:
            for action in macros:
                lab.restore(blob)
                if not lab.play([action] * chunk):
                    continue
                state = lab.state()
                spots = [(x, y) for kind, x, y in drops(lab.env) if kind in ("pop", "missile")]
                if state.missiles > before:
                    lab.restore(base)
                    lab.commit(path + [action] * chunk)
                    return
                if not spots:
                    continue
                tx, ty = min(spots, key=lambda sp: abs(sp[0] - state.samus_x) + abs(sp[1] - state.samus_y))
                score = abs(tx - state.samus_x) + 1.5 * abs(ty - state.samus_y) + 0.2 * (len(path) + chunk)
                key = (state.samus_x // 4, state.samus_y // 4, state.pose, state.velocity_y)
                if key not in seen:
                    seen.add(key)
                    kids.append((score, lab.blob(), path + [action] * chunk))
        if not kids:
            break
        kids.sort(key=lambda kid: kid[0])
        beam = kids[:width]
    lab.restore(base)
    raise RuntimeError("Main Shaft: no jump chain reaches the missile drop")


DOOR_MISSILES = 5
DOOR_X = 219  # stand here and the shots reach the red cap at x=224
DOOR_BAND = (1120, 1190)  # the cap spans block rows 70-73


def _select_missiles(lab: _Lab) -> None:
    if lab.state().selected_item != 1:
        lab.commit([_act("SELECT")] + [_IDLE] * 20)


def _open_door(lab: _Lab, *, limit: int = 700) -> None:
    """Drop down the right column, shoot the red cap five times, walk through.

    The column's far side (x>=208) is a ledge at y=1067, so the drop is made
    from x=194..205 and the walk to the door starts on the floor below it.
    """
    before = lab.state().missiles
    if before < DOOR_MISSILES:
        raise RuntimeError(f"Main Shaft: {before} missiles at the red door, need {DOOR_MISSILES}")
    _select_missiles(lab)
    at_door = 0
    for _ in range(limit):
        state = lab.state()
        if state.room_id == ROOM_EARLY_SUPERS and state.game_state == 8 and not state.door_transition:
            return
        if state.room_id != ROOM_MAIN_SHAFT:
            lab.commit([_IDLE])
        elif state.samus_y < DOOR_BAND[0]:
            names = ["LEFT"] if state.samus_x > 205 else ["RIGHT"] if state.samus_x < 194 else []
            lab.commit([_act(*names) if names else _IDLE])
        elif state.samus_x < DOOR_X - 8:
            lab.commit([_act("RIGHT")])
        else:
            # One press per eight frames; the cap opens on the fifth hit and
            # Samus walks on through with RIGHT held.
            shoot = at_door % 8 == 0 and state.missiles > before - DOOR_MISSILES
            at_door += 1
            lab.commit([_act("RIGHT", "X") if shoot else _act("RIGHT")])
    raise RuntimeError("Main Shaft: never settled in the Early Supers room")


def _hold(lab: _Lab, count: int, *names: str) -> None:
    lab.commit([_act(*names) if names else _IDLE] * count)


def _farm_door_ammo(lab: _Lab) -> None:
    """Work across the upper Zeelas from the elevator landing."""
    lab.commit(_human_slice()[:LEDGE_FRAME])
    shots = (
        ([("LEFT", "DOWN")], range(0, 13, 4), (None,)),
        ([("X",)], range(0, 121, 4), (90, 70)),
        ([("UP",)], range(0, 161, 4), (None, 90)),
    )
    for index, (aims, waits, spots) in enumerate(shots):
        if lab.state().missiles >= DOOR_MISSILES:
            return
        result = _snipe(lab, aims, waits, spots=spots)
        if result is None:
            raise RuntimeError(f"Main Shaft: no usable missile drop from Zeela {index + 1}")
        lab.commit(result[0])
        if index == 0:
            _collect(lab)
    while lab.state().missiles < DOOR_MISSILES:
        _reach_drop(lab)


def _mockball(lab: _Lab) -> None:
    """Reach the upper ledge runway and roll under the three gates.

    A rising door entry (``y < 385``, the TAS and WR line) lands running on the
    ledge; a floor entry first climbs out of the entrance pocket.
    """
    if lab.state().samus_y < 385:
        _hold(lab, 8, "RIGHT", "B", "A")
        _mockball_roll(lab, run_frames=tuple(range(62, 38, -2)), air_frames=(4, 5, 6, 7))
        return
    _pocket_to_runway(lab)
    _mockball_roll(lab, run_frames=(44, 42, 41, 40, 38, 36, 34, 32), air_frames=(6, 7))


def _pocket_to_runway(lab: _Lab) -> None:
    """Jump out of the floor-level entrance pocket onto the ledge runway."""
    from super_metroid.ram import parse_env_state

    pocket_snap = lab.env.em.get_state()
    pocket_seq = (
        (4, ("RIGHT",)), (4, ("RIGHT", "DOWN")), (8, ("LEFT",)),
        (4, ("RIGHT", "A")), (20, ("A",)), (4, ()),
    )
    picked_idle: int | None = None
    for idle_w in (9, 10, 7, 4, 2, 0, 8, 6, 3, 1, 12, 14):
        lab.env.em.set_state(pocket_snap)
        lab.env.data.update_ram()
        for _ in range(idle_w):
            lab.env.step(_IDLE)
        for count, keys in pocket_seq:
            act = _act(*keys) if keys else _IDLE
            for _ in range(count):
                lab.env.step(act)
        if 78 <= parse_env_state(lab.env, mode="nav").samus_x <= 95:
            picked_idle = idle_w
            break
    lab.env.em.set_state(pocket_snap)
    lab.env.data.update_ram()
    _hold(lab, 10 if picked_idle is None else picked_idle)
    for count, keys in pocket_seq:
        _hold(lab, count, *keys)
    if not 78 <= lab.state().samus_x <= 95:
        raise RuntimeError(f"Early Supers: missed the entrance runway at x={lab.state().samus_x}")


def _mockball_roll(lab: _Lab, *, run_frames: tuple[int, ...], air_frames: tuple[int, ...]) -> None:
    """From the ledge runway: run (shoulder pump), hop, morph, and roll to the far ledge."""
    from super_metroid.ram import parse_env_state

    def _ok(state: Any) -> bool:
        return state.room_id == ROOM_EARLY_SUPERS and (
            670 <= state.samus_x <= 691 and state.samus_y <= 365
            and state.pose in (29, 30) and state.momentum_x >= 2
        )

    def _attempt(run_f: int, jump_f: int, air_f: int, roll_f: int = 91, *, pump: bool = False) -> None:
        if pump:
            for t in range(run_f):
                if t % 2 == 0:
                    _hold(lab, 1, "RIGHT", "B", "L")
                else:
                    _hold(lab, 1, "RIGHT", "B")
        else:
            _hold(lab, run_f, "RIGHT", "B")
        _hold(lab, jump_f, "RIGHT", "B", "A")
        _hold(lab, air_f, "RIGHT", "B")
        _hold(lab, 1, "B", "A", "DOWN")
        _hold(lab, 2, "B", "A")
        _hold(lab, 1, "B", "A", "DOWN")
        _hold(lab, roll_f, "RIGHT", "B", "A")

    def _step_probe(rf: int, jf: int, af: int, *, pump: bool = False) -> int | None:
        if pump:
            a_p = _act("RIGHT", "B", "L")
            a_r = _act("RIGHT", "B")
            for t in range(rf):
                lab.env.step(a_p if t % 2 == 0 else a_r)
        else:
            a_r = _act("RIGHT", "B")
            for _ in range(rf):
                lab.env.step(a_r)
        for count, keys in (
            (jf, ("RIGHT", "B", "A")), (af, ("RIGHT", "B")),
            (1, ("B", "A", "DOWN")), (2, ("B", "A")), (1, ("B", "A", "DOWN")),
        ):
            act = _act(*keys)
            for _ in range(count):
                lab.env.step(act)
        a_roll = _act("RIGHT", "B", "A")
        for t in range(1, 93):
            lab.env.step(a_roll)
            if t >= 64:
                st_r = parse_env_state(lab.env, mode="nav")
                if _ok(st_r):
                    return t
                if st_r.samus_y > 370:
                    return None
        return None

    snap = lab.env.em.get_state()
    best_pump: tuple[int, int, int, int, int] | None = None
    for rf in run_frames:
        for jf in (2, 3):
            for af in air_frames:
                lab.env.em.set_state(snap)
                lab.env.data.update_ram()
                roll_t = _step_probe(rf, jf, af, pump=True)
                if roll_t is not None:
                    tot = rf + jf + af + 4 + roll_t
                    if best_pump is None or tot < best_pump[0]:
                        best_pump = (tot, rf, jf, af, roll_t)
    picked: tuple[int, int, int, int, bool] | None = None
    if best_pump is not None:
        picked = (best_pump[1], best_pump[2], best_pump[3], best_pump[4], True)
    else:
        candidates = [(40, 3, 7)] + [
            (rf, jf, af)
            for rf in (39, 41, 38, 42, 37, 43, 36, 44, 35, 45, 34, 46, 33, 47, 32, 48)
            for jf in (3, 4, 2)
            for af in (7, 6, 8)
        ]
        for rf, jf, af in candidates:
            lab.env.em.set_state(snap)
            lab.env.data.update_ram()
            roll_t = _step_probe(rf, jf, af, pump=False)
            if roll_t is not None:
                picked = (rf, jf, af, roll_t, False)
                break
    lab.env.em.set_state(snap)
    lab.env.data.update_ram()
    if picked is None:
        _attempt(40, 3, 7)
        state = lab.state()
        raise RuntimeError(f"Early Supers: mockball missed the far ledge at ({state.samus_x}, {state.samus_y})")
    _attempt(picked[0], picked[1], picked[2], picked[3], pump=picked[4])
    state = lab.state()
    if not _ok(state):
        raise RuntimeError(f"Early Supers: mockball missed the far ledge at ({state.samus_x}, {state.samus_y})")


def _collect_supers(lab: _Lab) -> None:
    """Shoot the chute block, wall-jump onto the shelf, and run to the tank."""
    before = lab.state().max_super_missiles
    _hold(lab, 8, "UP", "Y")
    # If mockball ended slightly left under the last shutter, release UP then tap UP to stand.
    for _ in range(10):
        st = lab.state()
        if st.samus_y <= 349 and st.pose not in (29, 30, 39, 40):
            break
        _hold(lab, 2)
        _hold(lab, 4, "UP")
    for frame in range(50):
        x = lab.state().samus_x
        if x < 684:
            _hold(lab, 1, "RIGHT")
        elif x > 686:
            _hold(lab, 1, "LEFT")
        else:
            _hold(lab, 1, "UP", *(("X",) if frame % 10 == 0 else ()))

    from super_metroid.ram import parse_env_state

    def _shelf_ok(st: Any) -> bool:
        return 657 <= st.samus_x <= 668 and 214 <= st.samus_y <= 224

    def _do_kick(wr: int, jf: int, kl: int) -> None:
        if wr:
            _hold(lab, wr, "RIGHT")
        _hold(lab, jf, "RIGHT", "A")
        _hold(lab, kl, "LEFT")
        _hold(lab, 1, "LEFT", "A")
        _hold(lab, 40, "A")
        _hold(lab, 48)

    snap = lab.env.em.get_state()
    picked_kick: tuple[int, int, int] | None = None
    for wr, jf, kl in [(1, 20, 2)] + [
        (w, j, k) for w in (2, 3, 4, 0, 5, 6, 8) for j in (20, 19, 21, 18, 22, 17, 23) for k in (2, 1, 3)
    ]:
        lab.env.em.set_state(snap)
        lab.env.data.update_ram()
        for count, keys in (
            (wr, ("RIGHT",)), (jf, ("RIGHT", "A")), (kl, ("LEFT",)),
            (1, ("LEFT", "A")), (40, ("A",)), (48, ()),
        ):
            if count:
                act = _act(*keys)
                for _ in range(count):
                    lab.env.step(act)
        if _shelf_ok(parse_env_state(lab.env, mode="nav")):
            picked_kick = (wr, jf, kl)
            break
    lab.env.em.set_state(snap)
    lab.env.data.update_ram()
    if picked_kick is None:
        _do_kick(1, 20, 2)
        raise RuntimeError(f"Early Supers: missed the shelf above the right chute at ({lab.state().samus_x}, {lab.state().samus_y})")
    _do_kick(*picked_kick)

    for frame in range(340):
        state = lab.state()
        if state.max_super_missiles == before + 5:
            return
        jump = frame < 48 or (
            225 <= state.samus_x <= 310 and (state.vertical_direction == 1 or frame % 2 == 0)
        )
        keys = ["LEFT", "B"]
        if jump:
            keys.append("A")
        if frame % 6 == 0:
            keys.append("X")
        _hold(lab, 1, *keys)
    raise RuntimeError("Early Supers: did not collect the Super Missile tank")


def _wait_pickup(lab: _Lab) -> None:
    for frame in range(400):
        _hold(lab, 1, *(("A",) if frame % 5 == 0 else ()))
        state = lab.state()
        if frame > 100 and state.game_state == 8 and state.pose not in (0, 138):
            return


def _descend_left_chute(lab: _Lab) -> None:
    """Dismiss the Super pack message and bomb down to the lower corridor."""
    _wait_pickup(lab)
    _hold(lab, 1, "DOWN")
    _hold(lab, 5)
    _hold(lab, 1, "DOWN")
    _hold(lab, 12)
    for frame in range(300):
        state = lab.state()
        if state.samus_y >= 420 and not state.vertical_direction:
            break
        keys = []
        if state.samus_x > 73:
            keys.append("LEFT")
            if frame % 38 == 0:
                keys.append("X")
        elif state.samus_x < 70:
            keys.append("RIGHT")
        elif frame % 40 == 0:
            keys.append("X")
        _hold(lab, 1, *keys)
    else:
        raise RuntimeError("Early Supers: did not descend the left chute")


def _return_with_bridge_missiles(lab: _Lab) -> None:
    """Bomb down the left chute, pick up the Missile pack, and exit left."""
    before = lab.state().max_missiles
    _descend_left_chute(lab)
    for frame in range(450):
        if lab.state().max_missiles == before + 5:
            break
        _hold(lab, 1, "RIGHT", *(("X",) if frame % 38 == 0 else ()))
    else:
        raise RuntimeError("Early Supers: did not collect Bridge Missile")

    _wait_pickup(lab)
    for frame in range(350):
        if lab.state().samus_x <= 98:
            break
        _hold(lab, 1, "LEFT", *(("X",) if frame % 38 == 0 else ()))
    _exit_to_main_shaft(lab)


def _exit_to_main_shaft(lab: _Lab) -> None:
    # The left hatch is one jump above the bomb-block corridor.
    _hold(lab, 8, "UP")
    for frame in range(420):
        state = lab.state()
        if state.room_id == ROOM_MAIN_SHAFT and state.game_state == 8 and not state.door_transition:
            return
        if state.room_id != ROOM_EARLY_SUPERS:
            _hold(lab, 1)
            continue
        keys = ["RIGHT" if frame < 10 else "LEFT"]
        if frame >= 10 and frame % 36 < 12:
            keys.append("A")
        if frame >= 10 and frame % 12 == 5:
            keys.append("X")
        _hold(lab, 1, *keys)
    raise RuntimeError("Early Supers: did not return to Main Shaft")


def _enter_dachora(lab: _Lab, *, use_super: bool = False) -> None:
    """Steer between the shaft ledges and open the red cap near the floor."""
    required = 1 if use_super else DOOR_MISSILES

    def ammo(state: Any) -> int:
        return state.super_missiles if use_super else state.missiles

    starting_ammo = ammo(lab.state())
    if starting_ammo < required:
        raise RuntimeError(f"Dachora: need {'one Super' if use_super else 'five Missiles'}")
    after_door = starting_ammo - required

    for frame in range(700):
        state = lab.state()
        if state.room_id == ROOM_DACHORA and state.game_state == 8 and not state.door_transition:
            return
        x, y = state.samus_x, state.samus_y
        keys: tuple[str, ...] = ()
        if state.room_id == ROOM_MAIN_SHAFT and state.game_state == 8:
            if y < 1650:
                if y < 1175:
                    lo, hi = 0, 124
                elif y < 1450:
                    lo, hi = 154, 165
                elif y < 1560:
                    lo, hi = 172, 182
                else:
                    lo, hi = 115, 127
                keys = ("RIGHT",) if x < lo else ("LEFT",) if x > hi else ()
            elif y != 1675 or x < 180:
                keys = ("RIGHT",)
            elif state.selected_item == 0 and ammo(state) > after_door:
                keys = ("SELECT",)
            else:
                fire = ammo(state) > after_door and frame % 12 == 0
                keys = ("RIGHT", "X") if fire else ("RIGHT",)
        _hold(lab, 1, *keys)
    raise RuntimeError("Main Shaft: never settled in Dachora Room")


def _jump_into_early_supers(lab: _Lab) -> bool:
    """With the hatch's fifth Missile fired, run and jump through it as it opens.

    A rising entry lands on the Early Supers ledge at once (the TAS and WR line),
    so that room skips its floor pocket. The run-up before the jump is searched on
    the ROM; it ends when the hatch opens, so the wait is the game's. Keeps the
    earliest settle whose entry is still airborne.
    """
    base = lab.blob()
    best: tuple[int, int] | None = None
    for wait in range(0, 36):
        lab.restore(base)
        lab.env.data.update_ram()
        frames = 0
        for _ in range(wait):
            lab.env.step(_act("RIGHT", "B"))
            frames += 1
        for _ in range(400):
            st = lab.state()
            if st.room_id == ROOM_EARLY_SUPERS and st.game_state == 8 and not st.door_transition:
                break
            in_shaft = st.room_id == ROOM_MAIN_SHAFT and st.game_state == 8
            lab.env.step(_act("RIGHT", "B", "A") if in_shaft else _act("RIGHT", "A"))
            frames += 1
        else:
            continue
        if st.samus_y < 385 and (best is None or frames < best[0]):
            best = (frames, wait)
    lab.restore(base)
    lab.env.data.update_ram()
    if best is None:
        return False
    frames, wait = best
    print(f"[early_supers_entry] jump-in: run {wait}f then jump, settles in {frames}f", flush=True)
    _hold(lab, wait, "RIGHT", "B")
    for _ in range(400):
        st = lab.state()
        if st.room_id == ROOM_EARLY_SUPERS and st.game_state == 8 and not st.door_transition:
            return True
        if st.room_id == ROOM_MAIN_SHAFT and st.game_state == 8:
            _hold(lab, 1, "RIGHT", "B", "A")
        else:
            _hold(lab, 1, "RIGHT", "A")
    raise RuntimeError(f"Early Supers: jump-in did not settle: {lab.state()}")


def _fast_stocked_early_supers_entry(lab: _Lab) -> bool:
    """Straight drop from the Green Brinstar elevator to the Early Supers red door when M >= 5.

    Skips the 600f human-tape Zeela farm when Samus already arrives with 5+ Missiles
    (e.g. post-Bomb-Torizo Clean runs), tucking left past the r56 col-10 ledge (x=160)
    and shifting right past the r68 center block (x=144) onto the y=1163 door sill.
    """
    if lab.state().missiles < DOOR_MISSILES:
        return False
    # 1. Ride elevator to bottom, holding RIGHT+B from y>=650 to exit on frame 0 of control.
    for _ in range(520):
        st = lab.state()
        if st.room_id != ROOM_MAIN_SHAFT:
            return False
        if st.samus_x != 128:
            break
        if st.samus_y >= 650:
            _hold(lab, 1, "RIGHT", "B")
        else:
            _hold(lab, 1)
    else:
        return False

    if lab.state().selected_item != 1:
        _hold(lab, 1, "RIGHT", "B", "SELECT")

    # 2. Straight drop to the y=1163 Early Supers door ledge.
    for _ in range(220):
        st = lab.state()
        if st.room_id != ROOM_MAIN_SHAFT:
            return False
        if st.samus_y >= 1135 and st.samus_x >= 175:
            break
        if st.samus_y < 690:
            btns: tuple[str, ...] = ("RIGHT", "B")
        elif st.samus_y < 915:
            btns = ("LEFT",) if st.samus_x > 148 else ("RIGHT",) if st.samus_x < 140 else ()
        elif st.samus_y < 1090:
            btns = ("RIGHT", "B") if st.samus_x < 168 else ("LEFT",) if st.samus_x > 192 else ()
        else:
            btns = ("RIGHT", "B")
        _hold(lab, 1, *btns)
    else:
        return False

    # 3. Fire 5 Missiles on the first ready rising edge (f % 2 == 0) and enter 0x9BC8.
    before_m = lab.state().missiles
    jump_tried = False
    for f in range(360):
        st = lab.state()
        if st.room_id == ROOM_EARLY_SUPERS and st.game_state == 8 and not st.door_transition:
            return True
        if st.room_id != ROOM_MAIN_SHAFT or st.game_state != 8 or st.door_transition:
            _hold(lab, 1)
            continue
        if st.selected_item != 1 and st.missiles > before_m - DOOR_MISSILES:
            _hold(lab, 1, "RIGHT", "B", "SELECT")
            continue
        want_shot = st.samus_x >= 175 and st.samus_y >= 1135 and st.missiles > before_m - DOOR_MISSILES and (f % 2 == 0)
        if st.missiles <= before_m - DOOR_MISSILES and not jump_tried:
            jump_tried = True
            if _jump_into_early_supers(lab):
                return True
        # Fallback: walk (without B) so 0x9BC8 enters at the same speed as _open_door.
        if st.missiles <= before_m - DOOR_MISSILES:
            _hold(lab, 1, "RIGHT")
        else:
            _hold(lab, 1, "RIGHT", "B", *(("X",) if want_shot else ()))
    return False


def play_main_shaft_to_early_supers(session: ControllerSession) -> SimpleNamespace:
    """Drop directly to Early Supers when stocked (M >= 5), else farm upper Zeelas."""
    if session.state.room_id != ROOM_MAIN_SHAFT:
        raise ValueError("Early Supers requires the Green Brinstar Main Shaft entry")
    lab = _Lab(session.env)
    entry = lab.blob()
    try:
        if not _fast_stocked_early_supers_entry(lab):
            lab.restore(entry)
            lab.actions.clear()
            _farm_door_ammo(lab)
            _open_door(lab)
    finally:
        lab.restore(entry)
    for action in lab.actions:
        session.step(action, "main_shaft_to_early_supers")
    return SimpleNamespace(fight=SimpleNamespace(rollout_restores=lab.restores))


def play_supers_only_to_main_shaft(session: ControllerSession) -> SimpleNamespace:
    """Collect the Super pack via fast mockball + beam chute climb/drop, then exit west."""
    from dataclasses import replace

    from super_metroid.routes.kpdr.wave.searched import wait_message
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_beam_best, play_door_leg

    if session.state.room_id != ROOM_EARLY_SUPERS:
        raise ValueError("Early Supers requires the west door entry")
    env = getattr(session, "env", None)
    lab = _Lab(env)
    entry = lab.blob()
    try:
        _mockball(lab)
        mockball_acts = list(lab.actions)
    finally:
        lab.restore(entry)

    # Try the fast beam climb + Super sprint + crumble-chute drop (~1,150-1,200f vs 1,574f).
    if env is not None:
        snap = env.em.get_state()
        for act in mockball_acts:
            env.em.set_button_mask(act, 0)
            env.em.step()
        env.data.update_ram()
        try:
            from super_metroid.routes.skills.race import RolloutSession

            class _Cap(RolloutSession):
                def __init__(self, e: Any) -> None:
                    super().__init__(e)
                    self.actions: list[np.ndarray] = []

                def step(self, action: np.ndarray, reason: str = "") -> Any:
                    self.actions.append(np.asarray(action, dtype=np.int8).copy())
                    return super().step(action, reason)

            cap = _Cap(env)
            st = cap.state
            chute_blk = 0x10002 + 2 * (18 * 48 + 42)
            # Both widths end standing on the corridor ledge, so the sprint leg starts
            # from a run, never mid-kick (a mid-air seat stalls that leg).
            climb = BeamSpec(
                room=ROOM_EARLY_SUPERS,
                guide=((st.samus_x, st.samus_y), (684, 340), (692, 290), (682, 240), (662, 176), (636, 123)),
                chords=(
                    "U", "U+X", "U+L+X", "U+R+X", "U+Y", "R", "L", "A", "R+A", "L+A",
                    "L+B", "L+B/L+B+l", "L+B+A", "R+B", "R+B+A", "L+X", "L+A+X", "-",
                ),
                goal="region", goal_x=(580, 646), goal_y=(114, 126), goal_grounded=True,
                chunk=2, width=360, per_cell=30, tube=76.0, speed_weight=10.0,
                max_frames=170, extra_frames=4, max_drop=48, miss_cost=16.0, footing_quota=0.3,
                no_damage=True,
                watch=((chute_blk, 0x1000), (0x0CCE, 1)),
                reward=((chute_blk, 0x1000, 0, 120.0), (0x0CCE, 1, 1, 15.0)),
            )
            play_beam_best(cap, (climb, replace(climb, width=600)), label="early_supers_climb")
            st_top = cap.state
            get = BeamSpec(
                room=ROOM_EARLY_SUPERS,
                guide=(
                    (st_top.samus_x, st_top.samus_y), (560, 123), (447, 123), (332, 123),
                    (247, 108), (185, 97), (120, 82), (82, 80),
                ),
                chords=("L+B", "L+B/L+B+l", "L+B+l/L+B", "L+B+A", "L+B+X", "L+B+A+X", "L+A", "L+X", "L", "A", "-"),
                goal="region", goal_x=(68, 86), goal_y=(74, 96),
                goal_words=((0x09CC, 1, st_top.max_super_missiles + 5),),
                chunk=2, width=360, per_cell=30, tube=84.0, speed_weight=12.0,
                max_frames=240, extra_frames=4, no_damage=True,
                watch=((0x0CCE, 1),), reward=((0x0CCE, 1, 1, 10.0),),
            )
            # The flyer that follows Samus to the pack (slot 5, 30 HP) waits beside it
            # through the message and hits her the frame it closes (v10/p3: -10 HP).
            # Two Power Beam hits on the run in kill it, so the chute exit starts clean.
            hp = _MSG_FLYER_HP
            kill = replace(
                get, goal_words=get.goal_words + ((hp, 1, 0),),
                watch=get.watch + ((hp, 1),), reward=get.reward + ((hp, 16, 0, 40.0), (hp, 1, 0, 60.0)),
            )
            # Where the flyer waits depends on the entry frame: from v10's leave the kill
            # cost nothing (1,118f), from v11's it took 93f more than the pickup. Race both
            # through the exit and keep the faster zero-damage line.
            pick_snap = env.em.get_state()
            pick_mark = len(cap.actions)
            trials: list[tuple[bool, int, str, list[np.ndarray]]] = []
            for name, spec in (("kill", kill), ("get", get)):
                env.em.set_state(pick_snap)
                env.data.update_ram()
                del cap.actions[pick_mark:]
                try:
                    play_beam(cap, spec, label=f"early_supers_{name}")
                    wait_message(cap, label="early_supers_msg", held=("LEFT",))
                    clean = _early_supers_exit(cap, env, play_door_leg, replace, BeamSpec)
                except TimeoutError as exc:
                    print(f"[early_supers_only] {name} pickup line failed: {exc}", flush=True)
                    continue
                trials.append((clean, len(cap.actions) - pick_mark, name, list(cap.actions[pick_mark:])))
                print(f"[early_supers_only] {name}: {len(cap.actions) - pick_mark}f from the top, clean={clean}", flush=True)
            if not trials:
                raise TimeoutError("early supers: no pickup line reached the Main Shaft")
            clean, frames, name, chosen = min(trials, key=lambda t: (not t[0], t[1]))
            print(f"[early_supers_only] chose {name} ({frames}f, clean={clean})", flush=True)
            del cap.actions[pick_mark:]
            cap.actions.extend(chosen)
            all_acts = mockball_acts + cap.actions
            env.em.set_state(snap)
            env.data.update_ram()
            for act in all_acts:
                session.step(act, "early_supers_only_fast")
            return SimpleNamespace(fight=SimpleNamespace(rollout_restores=lab.restores))
        except TimeoutError as exc:
            print(f"[early_supers_only] fast beam fallback: {exc}", flush=True)
            env.em.set_state(snap)
            env.data.update_ram()

    lab = _Lab(env)
    try:
        _mockball(lab)
        _collect_supers(lab)
        _descend_left_chute(lab)
        _exit_to_main_shaft(lab)
    finally:
        lab.restore(entry)
    for action in lab.actions:
        session.step(action, "early_supers_only")
    return SimpleNamespace(fight=SimpleNamespace(rollout_restores=lab.restores))


def _early_supers_exit(cap: Any, env: Any, play_door_leg: Any, replace: Any, BeamSpec: Any) -> bool:
    """Chute exit to the Main Shaft after the message: clean if one exists, else up to 15 damage."""
    st2 = cap.state
    west_cap = 0x10002 + 2 * (22 * 48 + 1)
    exit_spec = BeamSpec(
        room=ROOM_EARLY_SUPERS,
        guide=((st2.samus_x, st2.samus_y), (70, 140), (71, 235), (66, 327), (49, 383), (20, 395)),
        chords=(
            "D", "D+X", "L", "R", "L+B", "L+B/L+B+l", "L+B+l/L+B",
            "L+B+X", "L+B+A+X", "L+A+X", "L+X", "L+A", "L+B+A", "U", "A", "X", "-",
        ),
        goal="door", goal_x=(0, 42), goal_y=(370, 415),
        chunk=2, width=360, per_cell=30, tube=76.0, speed_weight=10.0,
        max_frames=160, extra_frames=6, max_damage=15, energy_weight=40.0,
        watch=((west_cap, 0x1000), (0x0CCE, 1), (0x0A1C, 1)),
        reward=((west_cap, 0x1000, 8, 80.0), (west_cap, 0x1000, 0, 140.0), (0x0CCE, 1, 1, 15.0)),
    )
    exit_snap = env.em.get_state()
    exit_mark = len(cap.actions)
    try:
        play_door_leg(cap, (replace(exit_spec, no_damage=True, max_damage=0),), ROOM_MAIN_SHAFT,
                      label="early_supers_chute_exit_clean", keep=8, settle_frames=260)
        return True
    except TimeoutError as exc:
        print(f"[early_supers_only] no clean chute exit, allowing 15 damage: {exc}", flush=True)
        env.em.set_state(exit_snap)
        env.data.update_ram()
        del cap.actions[exit_mark:]
        play_door_leg(cap, (exit_spec,), ROOM_MAIN_SHAFT, label="early_supers_chute_exit",
                      keep=8, settle_frames=260)
        return False


def play_reserve_tank_to_early_supers(session: ControllerSession) -> SuperMetroidState:
    """Collect the Brinstar Reserve Tank and jump back across the entrance pit."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

    entry = session.state
    if entry.room_id != ROOM_BRINSTAR_RESERVE or entry.game_state != 8 or entry.door_transition:
        raise ValueError("Brinstar Reserve requires the settled west door entry")

    pickup = BeamSpec(
        room=ROOM_BRINSTAR_RESERVE,
        guide=((entry.samus_x, entry.samus_y), (60, 139), (95, 105), (168, 139)),
        chords=("R+B", "R+B+X", "R+B+A", "-", "A", "R", "R+X", "L"),
        chunk=3, width=12, per_cell=4, goal_x=(145, 190), goal_y=(110, 155),
        goal_words=((ADDR_MAX_RESERVE_HEALTH, 100, entry.max_reserve_health // 100 + 1),),
        no_damage=True, max_frames=72, extra_frames=0, speed_weight=2,
    )
    picked = play_beam(session, pickup, label="reserve_pickup")
    # The pickup message freezes motion while the room still reports normal gameplay.
    freed = hold_until(
        session, lambda state: state.samus_x < picked.samus_x, "LEFT", "B",
        timeout=470, reason="reserve_pickup_message",
    )
    leave = BeamSpec(
        room=ROOM_BRINSTAR_RESERVE,
        guide=((freed.samus_x, freed.samus_y), (153, 139), (129, 108), (91, 104), (65, 139), (17, 139)),
        chords=("L+B", "L+B/L+B+r", "L+B+X", "L+B+A", "L+A", "L", "L+X", "-", "A"),
        chunk=3, width=20, per_cell=6, goal="door", goal_x=(0, 24), goal_y=(139, 140),
        goal_grounded=True,
        no_damage=True, max_frames=125, extra_frames=6, speed_weight=1,
    )
    return play_door_leg(
        session, (leave,), ROOM_EARLY_SUPERS, label="reserve_exit", keep=6,
        ready=lambda trial: trial.state.pose == 10 and trial.state.momentum_x >= 2,
    )


def play_main_shaft_to_dachora_with_super(session: ControllerSession) -> SimpleNamespace:
    """Drop straight down the col-4 shaft tube to Dachora and open it with one Super."""
    from super_metroid.routes.controller_common import hold as ctrl_hold
    from super_metroid.routes.skills.beam import BeamSpec, play_beam

    if session.state.room_id != ROOM_MAIN_SHAFT:
        raise ValueError("Dachora requires the Main Shaft entry")
    env = getattr(session, "env", None)
    if env is not None and session.state.super_missiles >= 1:
        snap = env.em.get_state()
        try:
            from super_metroid.routes.skills.race import RolloutSession

            class _Cap(RolloutSession):
                def __init__(self, e: Any) -> None:
                    super().__init__(e)
                    self.actions: list[np.ndarray] = []

                def step(self, action: np.ndarray, reason: str = "") -> Any:
                    self.actions.append(np.asarray(action, dtype=np.int8).copy())
                    return super().step(action, reason)

            cap = _Cap(env)
            energy0 = cap.state.health
            supers0 = cap.state.super_missiles
            fired = False
            for f in range(445):
                st = cap.state
                if st.room_id == ROOM_DACHORA and st.game_state == 8 and not st.door_transition:
                    if st.health >= energy0 and st.super_missiles == supers0 - 1:
                        acts = cap.actions
                        env.em.set_state(snap)
                        env.data.update_ram()
                        for act in acts:
                            session.step(act, "dachora_col4_drop")
                        return SimpleNamespace(fight=SimpleNamespace(rollout_restores=0))
                    break
                if st.room_id != ROOM_MAIN_SHAFT or st.game_state != 8 or st.door_transition:
                    ctrl_hold(cap, 1, "RIGHT", "B", reason="dachora_door_ride")
                    continue
                x, y = st.samus_x, st.samus_y
                if y >= 1570:
                    if (
                        not fired
                        and st.super_missiles == supers0
                        and st.selected_item == 2
                        and y >= 1650
                        and x >= 80
                        and st.facing_right
                        and f % 2 == 0
                    ):
                        ctrl_hold(cap, 1, "RIGHT", "B", "X", reason="dachora_fire_super")
                        if cap.state.super_missiles < supers0:
                            fired = True
                    else:
                        btns = ["RIGHT", "B"]
                        if fired and f % 2 == 0 and st.vertical_direction == 0:
                            btns.append("L")
                        elif not fired and st.selected_item != 2 and f % 2 == 0:
                            btns.append("SELECT")
                        ctrl_hold(cap, 1, *btns, reason="dachora_dash_in")
                    continue
                tx = 96 if y < 1205 else 72
                btns = []
                if x > tx + 3:
                    btns.extend(["LEFT", "B"])
                    if st.vertical_direction == 0 and f % 2 == 0:
                        btns.append("L")
                elif x < tx - 3:
                    btns.extend(["RIGHT", "B"])
                if st.selected_item != 2 and f % 2 == 0:
                    btns.append("SELECT")
                ctrl_hold(cap, 1, *btns, reason="dachora_col4")
        finally:
            if session.state.room_id != ROOM_DACHORA:
                env.em.set_state(snap)
                env.data.update_ram()
    fast_select_weapon(session, 2, label="dachora")
    if env is not None and session.state.super_missiles >= 1:
        st = session.state
        spec = BeamSpec(
            room=ROOM_MAIN_SHAFT,
            guide=(
                (st.samus_x, st.samus_y), (118, 1210), (158, 1340), (176, 1480),
                (122, 1600), (150, 1675), (195, 1675),
            ),
            chords=("L+B", "R+B", "L+B/L+B+l", "R+B/R+B+l", "L", "R", "-", "L+B+A", "R+B+A", "A"),
            goal="region",
            goal_x=(165, 205),
            goal_y=(1670, 1682),
            goal_grounded=True,
            chunk=2,
            width=240,
            per_cell=24,
            tube=80.0,
            speed_weight=8.0,
            max_frames=240,
            extra_frames=6,
        )
        try:
            play_beam(session, spec, label="dachora_drop_beam")
            before_s = session.state.super_missiles
            for f in range(240):
                cur = session.state
                if cur.room_id == ROOM_DACHORA and cur.game_state == 8 and not cur.door_transition:
                    return SimpleNamespace(fight=SimpleNamespace(rollout_restores=0))
                if cur.room_id != ROOM_MAIN_SHAFT or cur.game_state != 8 or cur.door_transition:
                    ctrl_hold(session, 1, "RIGHT", "B", reason="dachora_door_ride")
                elif cur.super_missiles == before_s and f % 4 == 0:
                    ctrl_hold(session, 1, "RIGHT", "B", "X", reason="dachora_fire_super")
                else:
                    ctrl_hold(session, 1, "RIGHT", "B", reason="dachora_dash_in")
        except TimeoutError as exc:
            print(f"[dachora_with_super] beam fallback: {exc}", flush=True)
    lab = _Lab(session.env)
    entry = lab.blob()
    try:
        _enter_dachora(lab, use_super=True)
    finally:
        lab.restore(entry)
    for action in lab.actions:
        session.step(action, "dachora_with_super")
    return SimpleNamespace(fight=SimpleNamespace(rollout_restores=lab.restores))
