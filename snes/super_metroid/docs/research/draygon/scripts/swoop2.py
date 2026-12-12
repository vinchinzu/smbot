"""Dev grid on a swoop: aim x jump x release (and morph timing).

swoop2.py state stand_x face
"""
import sys
from itertools import product
from dlib import Sess, act, w, sw, dray, samus
from retro_harness.env import make_env
from super_metroid.paths import GAME, GAME_DIR

TMP = "/home/v/.hermes/cache/scratch/opus-draygon.hyVO8lEg/"
env = make_env(GAME, "NONE", GAME_DIR, render_mode="rgb_array")
env.reset()
env.em.set_state(open(TMP + sys.argv[1] + ".state", "rb").read())
stand_x = int(sys.argv[2])
face = sys.argv[3]
s = Sess(env)
for _ in range(200):
    sx = s.state.samus_x
    if abs(sx - stand_x) <= 2:
        break
    s.step(act("RIGHT" if sx < stand_x else "LEFT", "X"))
for _ in range(3):
    s.step(act(face, "X"))
for _ in range(3):
    s.step(act("X"))
base = s.save()
r = env.get_ram()
print("base", s.state.samus_x, "charge", w(r, 0x0CD0), "D", sw(r, 0x0F7A), sw(r, 0x0F7E))


def run(aim, tj, tr, tm=None, n=240):
    s.load(base)
    dhp0 = dray(env.get_ram())["hp"]
    hp0 = s.state.health
    hit_d = None
    for i in range(n):
        b = list(aim)
        if i < tr:
            b.append("X")
        if tj is not None and tj <= i < tj + 22:
            b.append("A")
        if tm is not None and i in (tm, tm + 2):
            b = ["DOWN"]
        s.step(act(*b))
        if hit_d is None and dray(env.get_ram())["hp"] < dhp0:
            r = env.get_ram()
            hit_d = (i, sw(r, 0x0F7A), sw(r, 0x0F7E), s.state.samus_y)
    return dhp0 - dray(env.get_ram())["hp"], hp0 - s.state.health, hit_d


def run2(tr, plan, t0, n=240):
    """Fire diag-up charged at tr, then escape plan from t0."""
    s.load(base)
    dhp0 = dray(env.get_ram())["hp"]
    hp0 = s.state.health
    poses = []
    for i in range(n):
        b = ["R"] if i < t0 else []
        if i < tr:
            b.append("X")
        if i >= t0:
            k = i - t0
            if plan.startswith("morph"):
                gap = int(plan[5:])
                b = ["DOWN"] if k in (0, gap) else []
            elif plan == "runR":
                b = ["RIGHT", "B"]
            elif plan == "runL":
                b = ["LEFT", "B"]
            elif plan == "spinL":
                b = ["LEFT", "A"] if k < 25 else ["LEFT"]
            elif plan == "spinR":
                b = ["RIGHT", "A"] if k < 25 else ["RIGHT"]
            elif plan == "jump":
                b = ["A"] if k < 25 else []
        s.step(act(*b))
        if i == t0 + 12:
            poses.append(s.state.pose)
    return dhp0 - dray(env.get_ram())["hp"], hp0 - s.state.health, poses


for plan in ("morph4", "morph6", "morph8", "runR", "runL", "spinL", "spinR", "jump"):
    for t0 in (50, 60, 70, 80, 90):
        print(plan, t0, run2(46, plan, t0))
