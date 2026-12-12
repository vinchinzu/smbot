"""Dev lookahead on the goop phase from a saved state.

goop.py state
"""
import sys
from dlib import Sess, act, w, sw
from retro_harness.env import make_env
from super_metroid.paths import GAME, GAME_DIR

TMP = "/home/v/.hermes/cache/scratch/opus-draygon.hyVO8lEg/"
env = make_env(GAME, "NONE", GAME_DIR, render_mode="rgb_array")
env.reset()
env.em.set_state(open(TMP + sys.argv[1] + ".state", "rb").read())
s = Sess(env)
base = s.save()


def goops():
    r = env.get_ram()
    return sum(1 for i in range(18) if w(r, 0x1997 + 2 * i) == 0x8E50)


def run(name, policy, n=520):
    s.load(base)
    hp0, d0 = s.state.health, w(env.get_ram(), 0x0F8C)
    funcs = []
    maxg = 0
    for i in range(n):
        s.step(act(*policy(i, s.state, env.get_ram())))
        fn = w(env.get_ram(), 0x0FA8)
        if not funcs or funcs[-1][0] != "%04X" % fn:
            funcs.append(("%04X" % fn, i))
        maxg = max(maxg, goops())
    r = env.get_ram()
    print("%-22s dmg_dealt=%d taken=%d pose=%d S=(%d,%d) funcs=%s maxgoop=%d" % (
        name, d0 - w(r, 0x0F8C), hp0 - s.state.health, s.state.pose, s.state.samus_x, s.state.samus_y, funcs, maxg))


def stand_face_left_fire(period, aim=()):
    def p(i, st, r):
        if st.pose in (0x1D, 0x41, 0x31, 0x32) or st.samus_y > 445:
            return ["UP"] if i % 4 == 0 else []
        if i < 4:
            return ["LEFT"]
        return list(aim) + (["X"] if i % period == 0 else [])
    return p


def run_right(target):
    def p(i, st, r):
        if st.pose in (0x1D, 0x41, 0x31, 0x32) or st.samus_y > 445:
            return ["UP"] if i % 4 == 0 else []
        if st.samus_x < target:
            return ["RIGHT", "B"]
        return ["LEFT"] if i % 30 == 0 else []
    return p


def charge_horiz(i, st, r):
    if st.pose in (0x1D, 0x41, 0x31, 0x32) or st.samus_y > 445:
        return ["UP"] if i % 4 == 0 else []
    if i < 4:
        return ["LEFT"]
    return ["X"] if (i % 70) < 66 else []


run("idle", lambda i, st, r: [])
run("rapid_beam_p4", stand_face_left_fire(4))
run("rapid_beam_p2", stand_face_left_fire(2))
run("rapid_beam_diag_p4", stand_face_left_fire(4, ("R",)))
run("charge_horiz", charge_horiz)
run("run_right_420", run_right(420))
run("run_right_330", run_right(330))
