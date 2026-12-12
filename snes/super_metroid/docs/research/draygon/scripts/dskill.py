"""Prototype: reactive grapple-less Draygon skill (development draft).

Restore-free; reads RAM only. Uses a session with step(action) + env.
"""
from dataclasses import dataclass, field

from dlib import act, w, sw
from super_metroid.plm import snapshot_plms

FLOOR_Y = 443
TURRET_SHOT = 0x8E5E
TURRETS = {"BR": ((472, 344), 0xDDC5), "TR": ((472, 248), 0xDDC5), "BL": ((40, 296), 0xDCEA)}
WEAPON_BEAM, WEAPON_MISSILE, WEAPON_SUPER = 0, 1, 2
INTRO_FUNCS = (0x871B, 0x878B)


@dataclass
class Cfg:
    tr_fire_y: tuple = (244, 255)
    br_x: tuple = (405, 417)
    br_fire_y: tuple = (340, 353)
    bl_x: tuple = (176, 184)
    break_bl: bool = True
    patrol: tuple = (150, 360)


@dataclass
class Mem:
    prev: dict = field(default_factory=dict)
    vel: dict = field(default_factory=dict)
    a_prev: bool = False
    sel_prev: bool = False
    x_prev: bool = False
    goal: int = 360
    last_fire: int = -99
    tr_tried: bool = False
    ammo_prev: tuple = (0, 0)


def facing_right(ram):
    return bool(w(ram, 0x0A1E) & 0x08)


def turret_intact(ram):
    plms = dict(((p["px"], p["py"]), p["inst"]) for p in snapshot_plms(ram))
    return dict((name, plms.get(pos) == inst) for name, (pos, inst) in TURRETS.items())


def turret_shots(ram, mem):
    cur = []
    for i in range(18):
        if w(ram, 0x1997 + 2 * i) == TURRET_SHOT:
            cur.append((i, w(ram, 0x1A4B + 2 * i), w(ram, 0x1A93 + 2 * i)))
    for i, x, y in cur:
        mem.vel[i] = (x - mem.prev[i][0], y - mem.prev[i][1]) if i in mem.prev else (0, 0)
    mem.prev = dict((i, (x, y)) for i, x, y in cur)
    return cur


def shot_threat(cur, mem, sx, sy, horizon=30):
    best = None
    for i, x, y in cur:
        vx, vy = mem.vel.get(i, (0, 0))
        if vx == 0 and vy == 0:
            continue
        for t in range(horizon):
            if abs(x + vx * t - sx) < 14 and abs(y + vy * t - (sy - 6)) < 26:
                if best is None or t < best[0]:
                    best = (t, vx, vy, y + vy * t)
                break
    return best


def toward_weapon(st, mem, want):
    if st.selected_item == want or mem.sel_prev:
        return []
    return ["SELECT"]


def intro_step(s, env, cfg, mem, f):
    """One frame of the intro: drop + Super TR, missiles BR/BL, dodge, charge."""
    ram = env.get_ram()
    st = s.state
    sx, sy = st.samus_x, st.samus_y
    vdir = st.vertical_direction
    grounded = vdir == 0 and sy >= FLOOR_Y - 1
    intact = turret_intact(ram)
    cur = turret_shots(ram, mem)
    fr = facing_right(ram)
    btn = []
    fired_ammo = False
    if not mem.tr_tried and intact["TR"] and st.super_missiles > 0 and sy < FLOOR_Y - 4:
        task = "TR"
        if st.selected_item != WEAPON_SUPER:
            btn = toward_weapon(st, mem, WEAPON_SUPER)
            if vdir == 0 and sx < 400:
                btn = btn  # hold position at the ledge edge until Super is up
            elif vdir == 0:
                btn = btn + (["LEFT"] if not btn else [])
        elif vdir == 0 and sy < 200:
            btn = ["LEFT"]
        else:
            if not fr:
                btn = ["RIGHT"]
            if fr and cfg.tr_fire_y[0] <= sy <= cfg.tr_fire_y[1]:
                btn.append("X")
                mem.tr_tried = True
    elif sy < FLOOR_Y - 4 and vdir != 1 and not mem.a_prev and f < 260:
        task = "land"
    elif intact["BR"] and (st.missiles >= 3 or st.super_missiles > 0):
        task = "BR"
        want = WEAPON_SUPER if st.super_missiles > 0 else WEAPON_MISSILE
        lo, hi = cfg.br_x
        if st.selected_item != want:
            btn = toward_weapon(st, mem, want)
        elif grounded and sx < lo:
            btn = ["RIGHT"]
        elif grounded and sx > hi:
            btn = ["LEFT"]
        elif grounded and not fr:
            btn = ["RIGHT"]
        elif grounded and not mem.a_prev and f - mem.last_fire > 12:
            btn = ["A"]
        elif vdir == 1:
            btn = ["A"]
            if cfg.br_fire_y[0] <= sy <= cfg.br_fire_y[1] and fr and not mem.x_prev:
                btn.append("X")
                fired_ammo = True
    elif cfg.break_bl and intact["BL"] and st.missiles >= 3:
        task = "BL"
        btn = aim_fire(st, mem, f, ram, WEAPON_MISSILE, cfg.bl_x, "LEFT")
        fired_ammo = "X" in btn
    else:
        task = "ready"
        if st.selected_item != WEAPON_BEAM:
            btn = toward_weapon(st, mem, WEAPON_BEAM)
        else:
            lo, hi = cfg.patrol
            if sx >= hi:
                mem.goal = lo
            elif sx <= lo:
                mem.goal = hi
            btn = ["RIGHT" if mem.goal > sx else "LEFT", "X"]
    threat = shot_threat(cur, mem, sx, sy)
    if threat and task in ("ready", "BL", "BR") and grounded and not mem.a_prev:
        btn = [b for b in btn if b not in ("X", "R")] + ["A"]
        fired_ammo = False
    if fired_ammo:
        mem.last_fire = f
    mem.a_prev = "A" in btn
    mem.sel_prev = "SELECT" in btn
    mem.x_prev = "X" in btn and st.selected_item != WEAPON_BEAM
    s.step(act(*btn))
    return task


def aim_fire(st, mem, f, ram, weapon, xwin, face):
    sx = st.samus_x
    if st.selected_item != weapon:
        return toward_weapon(st, mem, weapon)
    lo, hi = xwin
    if st.vertical_direction != 0:
        return []
    if sx < lo:
        return ["RIGHT"] if (sx < lo - 6 or f % 3 == 0) else []
    if sx > hi:
        return ["LEFT"] if (sx > hi + 6 or f % 3 == 0) else []
    if (face == "RIGHT") != facing_right(ram):
        return [face]
    if f - mem.last_fire > 24 and not mem.x_prev and st.pose in (5, 6):
        return ["R", "X"]
    return ["R"]
