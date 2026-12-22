"""Shared pieces of the searched Wave-detour legs (V11).

The room modules own their guide lines. This holds what every one of them
needs: red-door caps that open to exactly one Super, switching weapon without
letting go of the pad, and sitting through an item message box.
"""

from __future__ import annotations

from typing import Any

from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import hold
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import chord

# D-pad, run, jump. No Down: a search morphs through any drop with it, which
# reads as a mistake on video. Legs that need the ball add it themselves.
MOVE = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "X")
SHOOT_LEFT = ("L+X", "L+B+X", "L+A+X", "L+A+B+X")
SHOOT_RIGHT = ("R+X", "R+B+X", "R+A+X", "R+A+B+X")

_MISSILES, _SUPERS = 0x09C6, 0x09CA
_PROJECTILES = 0x0CCE
_GAME_CLOCK_FRAMES = 0x09DA
_OPENING, _AIR = 8, 0  # block types of a door cap or gate after its shot lands


def block_addr(x: int, y: int, width_blocks: int) -> int:
    """Level-data word of the block under room pixel ``(x, y)``."""
    return 0x10002 + 2 * ((y // 16) * width_blocks + x // 16)


def cap_open(cap: int, points: float = 120.0) -> dict[str, Any]:
    """BeamSpec fields for a door the beam opens: reward the cap, keep shots distinct."""
    return {
        "reward": ((cap, 4096, _OPENING, points), (cap, 4096, _AIR, points)),
        "watch": ((_PROJECTILES, 1),),
    }


def one_super_door(cap: int, supers: int) -> dict[str, Any]:
    """BeamSpec fields for a red door opened by exactly one of ``supers`` Supers.

    A path lives while the Super is unfired, in flight, or has hit the cap, so a
    wasted shot ends it; a second shot cannot reach the goal and costs score.
    """
    spent = tuple((_SUPERS, 1, left, -600.0) for left in range(max(0, supers - 3), supers - 1))
    return {
        "need": (
            (_SUPERS, 1, supers), (_PROJECTILES, 1, 1), (_PROJECTILES, 1, 2),
            (cap, 4096, _OPENING), (cap, 4096, _AIR),
        ),
        "goal_words": ((_SUPERS, 1, supers - 1),),
        "reward": ((cap, 4096, _OPENING, 150.0), (cap, 4096, _AIR, 150.0)) + spent,
        "watch": ((_PROJECTILES, 1), (_SUPERS, 1)),
    }


def five_missile_door(cap: int, missiles: int) -> dict[str, Any]:
    """BeamSpec fields for a red door opened by exactly five of ``missiles`` Missiles.

    Each shot scores, so the search sees progress long before the cap gives way.
    """
    fired = tuple((_MISSILES, 1, missiles - n, 35.0 * n) for n in range(1, 6))
    return {
        "reward": ((cap, 4096, _OPENING, 400.0), (cap, 4096, _AIR, 400.0)) + fired,
        "watch": ((_PROJECTILES, 1), (_MISSILES, 1)),
        "goal_words": ((_MISSILES, 1, missiles - 5),),
    }


def select_moving(session: ControllerSession, target: int, buttons: tuple[str, ...], *, label: str) -> None:
    """Tap SELECT round to ``target`` while ``buttons`` stay held."""
    for _ in range(5):
        if session.state.selected_item == target:
            return
        hold(session, 1, *buttons, "SELECT", reason=f"{label}_select")
        hold(session, 1, *buttons, reason=f"{label}_select_release")
    if session.state.selected_item != target:
        raise RuntimeError(f"{label}: could not select weapon {target}: {session.state}")


_BEAMS = 0x09A8


def collect_orb(session: ControllerSession, *, label: str, beam: int, limit: int = 150) -> int:
    """Run right, jump and shoot a Chozo orb: the fastest timing the ROM allows.

    A guide line is no help here (nothing shows until the shot lands, 30f later),
    so every jump frame, jump length and shot frame is tried from the live
    snapshot. Returns the frames played.
    """
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: the orb search needs a session with an emulator (.env)")
    rows = {keys: chord(keys) for keys in ("R+B", "R+B+A", "R+B+X", "R+B+A+X")}
    start = env.em.get_state()

    def collected() -> bool:  # the block view is a snapshot: take it fresh
        return bool(int(env.data.memory.blocks[0x7E0000][_BEAMS]) & beam)

    def play(keys: list[str], *, every: bool) -> int:
        """Play ``keys`` from the start; frames to the pickup, or 0."""
        env.em.set_state(start)
        for frame, key in enumerate(keys, start=1):
            env.em.set_button_mask(rows[key], 0)
            env.em.step()
            if every and collected():
                return frame
        return len(keys) if not every and collected() else 0

    best: list[str] = []
    for jump in range(0, 52, 2):
        for held in (4, 10, 24):
            for shot in range(0, 52, 2):
                keys = [
                    "R+B" + ("+A" if jump <= f < jump + held else "") + ("+X" if shot <= f < shot + 2 else "")
                    for f in range(len(best) - 1 if best else limit)
                ]
                # Only a strictly faster try can still hold the beam on its last frame.
                if play(keys, every=False):
                    best = keys[: play(keys, every=True)]
    env.em.set_state(start)
    if not best:
        raise TimeoutError(f"{label}: no jump and shot reached the orb within {limit}f: {session.state}")
    for key in best:
        session.step(rows[key], label)
    if not session.state.collected_beams & beam:
        raise RuntimeError(f"{label}: live replay missed the orb: {session.state}")
    print(f"[{label}] beam collected in {len(best)}f", flush=True)
    return len(best)


def wait_message(session: ControllerSession, *, label: str, held: tuple[str, ...] = ()) -> SuperMetroidState:
    """Sit through an item message box: game state stays 8, the game clock stops."""
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: the message wait needs a session with an emulator (.env)")
    picked = session.frame
    clock = read_wram_u16(env, _GAME_CLOCK_FRAMES)
    for _ in range(600):
        if read_wram_u16(env, _GAME_CLOCK_FRAMES) != clock:
            break
        hold(session, 1, *held, reason=f"{label}_message")
    else:
        raise TimeoutError(f"{label}: message box never closed: {session.state}")
    print(f"[{label}] forced wait: message box {session.frame - picked}f", flush=True)
    return session.state
