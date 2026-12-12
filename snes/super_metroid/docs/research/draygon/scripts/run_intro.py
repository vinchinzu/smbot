"""Run the prototype intro from r209 (optionally with entry delay) and report.

run_intro.py [delay] [save_name]
"""
import sys
import numpy as np
from dlib import boot, Sess, samus, dray, act
from dskill import Cfg, Mem, intro_step, turret_intact, INTRO_FUNCS

TMP = "/home/v/.hermes/cache/scratch/opus-draygon.hyVO8lEg/"
delay = int(sys.argv[1]) if len(sys.argv) > 1 else 0
save = sys.argv[2] if len(sys.argv) > 2 else None
env = boot()
s = Sess(env)
for _ in range(delay):
    s.step(act())
cfg = Cfg(break_bl=False)
mem = Mem()
hp = s.state.health
tasks = []
for f in range(1600):
    r = env.get_ram()
    if dray(r)["ai"] not in INTRO_FUNCS:
        break
    t = intro_step(s, env, cfg, mem, f)
    if not tasks or tasks[-1][0] != t:
        tasks.append((t, f, s.state.samus_x, s.state.samus_y, s.state.missiles, s.state.super_missiles))
    if s.state.health < hp:
        print("HIT", f, hp - s.state.health, s.state.samus_x, s.state.samus_y, t)
        hp = s.state.health
r = env.get_ram()
print("tasks", tasks)
print("end f", f, samus(r), turret_intact(r), "ai %04X" % dray(r)["ai"])
if save:
    open(TMP + save + ".state", "wb").write(env.em.get_state())
    np.save(TMP + save + "_actions.npy", np.array(s.actions, dtype=np.uint8))
    print("saved", save, len(s.actions))
