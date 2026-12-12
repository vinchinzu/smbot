"""Run prototype fight from a saved intro-end state; log TSV + phase summary.

run_fight.py state [max_frames] [tag]
"""
import sys
from dlib import Sess, act, w, sw
from retro_harness.env import make_env
from super_metroid.paths import GAME, GAME_DIR
from super_metroid.ram import read_bank7e_wram
from dfight import FCfg, FMem, fight_step

TMP = "/home/v/.hermes/cache/scratch/opus-draygon.hyVO8lEg/"
env = make_env(GAME, "NONE", GAME_DIR, render_mode="rgb_array")
env.reset()
env.em.set_state(open(TMP + sys.argv[1] + ".state", "rb").read())
n = int(sys.argv[2]) if len(sys.argv) > 2 else 6000
tag = sys.argv[3] if len(sys.argv) > 3 else "fight"
save_at = set(int(x) for x in sys.argv[4].split(",")) if len(sys.argv) > 4 else set()
s = Sess(env)
cfg = FCfg()
mem = FMem()
out = open(TMP + "f_" + tag + ".tsv", "w")
hp = s.state.health
dhp = w(env.get_ram(), 0x0F8C)
prev_func = None
for f in range(n):
    if f in save_at:
        open(TMP + "%s_at%d.state" % (tag, f), "wb").write(env.em.get_state())
    reason, func, dx, dy = fight_step(s, env, cfg, mem, f)
    r = env.get_ram()
    st = s.state
    nd = w(r, 0x0F8C)
    proj = " ".join("%X@%d,%d" % (w(r, 0x1997 + 2 * i), w(r, 0x1A4B + 2 * i), w(r, 0x1A93 + 2 * i)) for i in range(18) if w(r, 0x1997 + 2 * i))
    out.write("\t".join(map(str, [f, "%04X" % func, dx, dy, nd, st.samus_x, st.samus_y, st.health, st.pose, reason, w(r, 0x0CD0), proj])) + "\n")
    if st.health < hp:
        print("  HIT f", f, "-%d" % (hp - st.health), "S", st.samus_x, st.samus_y, "pose", st.pose, "D", dx, dy, "%04X" % func, reason)
        hp = st.health
    if nd < dhp:
        print("  DMG f", f, "-%d" % (dhp - nd), "->", nd, "D", dx, dy, "S", st.samus_x, st.samus_y, "%04X" % func)
        dhp = nd
    if func != prev_func:
        print("func %04X f %d D %d,%d S %d,%d hp %d" % (func, f, dx, dy, st.samus_x, st.samus_y, st.health))
        prev_func = func
    if st.health == 0:
        print("DEAD", f)
        break
    if read_bank7e_wram(env)[0xD82C] & 1:
        print("BOSS BIT", f)
        break
print("end", f, "samus", st.health, "draygon", nd, "releases", mem.releases, "m", st.missiles)
