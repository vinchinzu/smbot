"""Private Draygon probe helpers (development only; read-only RAM, no writes)."""
import sys
from pathlib import Path

ROOT = Path("/home/v/01_projects/11_games/retro")
sys.path[:0] = [str(ROOT), str(ROOT / "snes")]

import numpy as np  # noqa: E402

from retro_harness.repo import ensure_import_paths  # noqa: E402

ensure_import_paths()

from retro_harness.env import make_env, read_state_bytes  # noqa: E402
from retro_harness.actions import idle_action  # noqa: E402
from super_metroid.paths import GAME, GAME_DIR, SCRATCH_STATE_DIR  # noqa: E402
from super_metroid.ram import parse_state, read_bank7e_wram  # noqa: E402

BUTTONS = ["B", "Y", "SELECT", "START", "UP", "DOWN", "LEFT", "RIGHT", "A", "X", "L", "R"]
R209 = SCRATCH_STATE_DIR / "v7_post_kraid_hj_botwoon_r209_clean.state"


def act(*names):
    a = np.zeros(12, dtype=np.uint8)
    for n in names:
        a[BUTTONS.index(n)] = 1
    return a


def names_of(a):
    return tuple(BUTTONS[i] for i in range(12) if a[i])


def boot(path=R209):
    env = make_env(GAME, "NONE", GAME_DIR, render_mode="rgb_array")
    env.reset()
    env.em.set_state(read_state_bytes(Path(path)))
    return env


def w(ram, a):
    return int(ram[a]) | (int(ram[a + 1]) << 8)


def sw(ram, a):
    v = w(ram, a)
    return v - 0x10000 if v & 0x8000 else v


class Sess:
    """ControllerSession over a raw env; records every action."""

    def __init__(self, env):
        self.env = env
        self.frame = 0
        self.actions = []
        self.state = parse_state(env.get_ram(), frame=0)

    def step(self, action, reason=""):
        a = np.asarray(action, dtype=np.uint8)
        self.env.step(a)
        self.actions.append(a.copy())
        self.frame += 1
        self.state = parse_state(self.env.get_ram(), frame=self.frame)
        return self.state

    def save(self):
        return (self.env.em.get_state(), self.frame, len(self.actions), self.state)

    def load(self, snap):
        st, fr, n, s = snap
        self.env.em.set_state(st)
        self.frame = fr
        del self.actions[n:]
        self.state = s


def dray(ram):
    """Draygon slot 0 + key AI words."""
    b = 0x0F78
    return dict(
        id=w(ram, b), x=w(ram, b + 2), y=w(ram, b + 6), hp=w(ram, b + 0x14),
        fn=w(ram, b + 0x30 - 0x30 + 0x30), ai=w(ram, 0x0FA8),
        v=[w(ram, 0x0FA8 + 2 * i) for i in range(8)],
        inst=w(ram, b + 0x12), flash=w(ram, b + 0x1C), inv=w(ram, 0x0FA0),
    )


def samus(ram):
    return dict(x=w(ram, 0x0AF6), y=w(ram, 0x0AFA), hp=w(ram, 0x09C2), pose=w(ram, 0x0A1C),
                mv=int(ram[0x0A1F]), charge=w(ram, 0x0CD0), sel=w(ram, 0x09D2),
                m=w(ram, 0x09C6), s=w(ram, 0x09CA), pb=w(ram, 0x09CE), iframes=w(ram, 0x18A8))


def slots(ram, n=16):
    out = []
    for i in range(n):
        b = 0x0F78 + 0x40 * i
        eid = w(ram, b)
        if eid:
            out.append((i, hex(eid), w(ram, b + 2), w(ram, b + 6), w(ram, b + 0x14), hex(w(ram, b + 0x30 - 0x30 + 0x30))))
    return out
