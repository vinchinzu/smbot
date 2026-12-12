"""Dev lookahead: damage per weapon on a swoop, and grab escape options.

exp1.py dmg  -> from r209 + V5 tape prefix, test weapons as Draygon approaches
exp1.py grab -> from maridia_probe_row209 + V5 tape to grab, test escapes
"""
import sys
import numpy as np
from dlib import ROOT, boot, Sess, dray, samus, act, w, SCRATCH_STATE_DIR

mode = sys.argv[1]
tape = np.load(ROOT / "snes/super_metroid/recordings/search_development_clean/draygon_grappleless_exit_clean.npz")["actions"]


def run(s, seq):
    log = []
    for a in seq:
        s.step(a)
        r = s.env.get_ram()
        log.append((dray(r)["hp"], samus(r)["hp"], "%04X" % dray(r)["ai"], samus(r)["pose"]))
    return log


def sel(s, want):
    for _ in range(12):
        if s.state.selected_item == want:
            return
        s.step(act("SELECT"))
        s.step(act())


if mode == "dmg":
    env = boot()
    s = Sess(env)
    F = int(sys.argv[2]) if len(sys.argv) > 2 else 1540
    for a in tape[:F]:
        s.step(a)
    base = s.save()
    r = env.get_ram()
    print("at", F, dray(r)["hp"], "%04X" % dray(r)["ai"], samus(r))
    tests = {
        "beam_tap": [act("X"), act()] * 30,
        "beam_tap_left": [act("LEFT", "X"), act("LEFT")] * 30,
        "beam_tap_upleft": [act("UP", "X"), act("UP")] * 30,
        "missile": "M",
        "super": "S",
    }
    for name, seq in tests.items():
        s.load(base)
        if seq == "M":
            sel(s, 1)
            seq = [act("X"), act()] * 30
        elif seq == "S":
            sel(s, 2)
            seq = [act("X"), act()] * 30
        log = run(s, seq)
        hps = [l[0] for l in log]
        drops = [(i, hps[i - 1] - hps[i]) for i in range(1, len(hps)) if hps[i] != hps[i - 1]]
        print(name, "drops", drops, "samus", log[-1][1], "m/s", s.state.missiles, s.state.super_missiles)
elif mode == "grab":
    env = boot(SCRATCH_STATE_DIR / "maridia_probe_row209_clean.state")
    s = Sess(env)
    F = int(sys.argv[2]) if len(sys.argv) > 2 else 2110
    for a in tape[:F]:
        s.step(a)
    base = s.save()
    r = env.get_ram()
    print("at", F, dray(r)["hp"], "%04X" % dray(r)["ai"], samus(r))
    pats = {
        "idle": [act()] * 300,
        "mash_lr": [act("LEFT") if i % 2 else act("RIGHT") for i in range(300)],
        "mash_lr4": [act("LEFT") if (i // 2) % 2 else act("RIGHT") for i in range(300)],
        "mash_ud": [act("UP") if i % 2 else act("DOWN") for i in range(300)],
        "mash_a": [act("A") if i % 2 else act() for i in range(300)],
        "beam_tap": [act("X") if i % 2 else act() for i in range(300)],
        "beam_tap_up": [act("UP", "X") if i % 2 else act("UP") for i in range(300)],
        "beam_tap_dn": [act("DOWN", "X") if i % 2 else act("DOWN") for i in range(300)],
        "missiles": "M",
        "supers": "S",
    }
    for name, seq in pats.items():
        s.load(base)
        if seq == "M":
            sel(s, 1)
            seq = [act("X") if i % 2 else act() for i in range(300)]
        elif seq == "S":
            sel(s, 2)
            seq = [act("X") if i % 2 else act() for i in range(300)]
        log = run(s, seq)
        rel = next((i for i, l in enumerate(log) if l[3] not in range(186, 192)), None)
        hps = [l[0] for l in log]
        print("%-12s release@%s dhp=%d samus=%d ai=%s m/s=%d/%d" % (name, rel, hps[0] - hps[-1], log[-1][1], log[-1][2], s.state.missiles, s.state.super_missiles))
