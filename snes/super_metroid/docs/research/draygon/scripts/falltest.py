"""From the r209 entry: walk off the ledge, turn right, fire at TR during the fall."""
import sys
from dlib import boot, Sess, act, w
from dskill import turret_intact

env = boot()
s = Sess(env)
base = s.save()


def proj():
    ram = env.get_ram()
    for i in range(10):
        if w(ram, 0x0C18 + 2 * i):
            return (w(ram, 0x0B64 + 2 * i), w(ram, 0x0B78 + 2 * i))
    return None


def sel(want):
    for _ in range(12):
        if s.state.selected_item == want:
            return
        s.step(act("SELECT"))
        s.step(act())


# Where does the fall start?
for k in range(80):
    s.step(act("LEFT"))
    if s.state.vertical_direction != 0:
        print("fall starts k", k, "x", s.state.samus_x, "y", s.state.samus_y)
        break
for weapon in (2, 1):
    for ylo in (236, 240, 244, 248, 252):
        for drift in (0, 1):
            s.load(base)
            sel(weapon)
            fired = None
            last = None
            for f in range(160):
                st = s.state
                b = []
                if st.vertical_direction == 0 and st.samus_y < 200:
                    b = ["LEFT"]
                else:
                    if drift or not (w(env.get_ram(), 0x0A1E) & 0x08):
                        b = ["RIGHT"]
                    if fired is None and st.samus_y >= ylo and (w(env.get_ram(), 0x0A1E) & 0x08):
                        b.append("X")
                        fired = (f, st.samus_x, st.samus_y)
                s.step(act(*b))
                p = proj()
                if p:
                    last = p
            print("w", weapon, "ylo", ylo, "drift", drift, "fired", fired, "proj_end", last, turret_intact(env.get_ram()), "m/s", s.state.missiles, s.state.super_missiles)
