"""Prototype reactive Draygon body-fight controller v1 (restore-free, read-only RAM)."""
from dataclasses import dataclass, field

from dlib import act, w, sw

FLOOR_Y = 443
CHARGE_FULL = 60
MORPH_POSES = (0x1D, 0x41, 0x31, 0x32, 0x37, 0x38, 0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E, 0x7F, 0x80)
SWOOP_FUNCS = (0x87F4, 0x88B1, 0x8922, 0x8951, 0x89B3, 0x8A00, 0x8A50, 0x8A90)
GOOP_FUNCS = (0x8B0A, 0x8B52, 0x8BAE, 0x8C33, 0x8C8E, 0x8CD4, 0x8D30)
CHASE_FUNCS = (0x8E19,)
GRAB_FUNCS = (0x8F1E, 0x8FD6, 0x90D4, 0x9105, 0x9124)
POSE_AIM = {
    ("RIGHT", ()): (1, 9, 0x27),
    ("LEFT", ()): (2, 10, 0x28),
    ("RIGHT", ("R",)): (5,),
    ("LEFT", ("R",)): (6,),
    ("RIGHT", ("UP",)): (3,),
    ("LEFT", ("UP",)): (4,),
}


@dataclass
class FCfg:
    near_x: int = 92
    near_y: int = 96
    lookahead: int = 14
    diag_tol: int = 40
    horiz_tol: int = 30
    up_tol: int = 30
    fire_range: int = 240
    home_x: int = 256
    home_tol: int = 60
    goop_fire_period: int = 2


@dataclass
class FMem:
    px: int = 0
    py: int = 0
    vx: float = 0.0
    vy: float = 0.0
    mash: int = 0
    x_prev: bool = False
    down_prev: int = -99
    releases: int = 0
    first: bool = True
    goop_shot_done: bool = False
    phase: str = ""


def is_morphed(pose):
    return pose in MORPH_POSES


def classify(func):
    if func in GRAB_FUNCS:
        return "grab"
    if func in CHASE_FUNCS:
        return "chase"
    if func in GOOP_FUNCS:
        return "goop"
    if func in SWOOP_FUNCS:
        return "swoop"
    return "other"


def alignment(cfg, sx, sy, dx, dy):
    ddx, ddy = dx - sx, dy - (sy - 10)
    if abs(ddx) > cfg.fire_range or not (-40 < dx < 552 and -40 < dy < 552):
        return None
    if abs(ddy) <= cfg.horiz_tol:
        return ()
    if ddy < 0 and abs(abs(ddx) + ddy) <= cfg.diag_tol:
        return ("R",)
    if ddy < 0 and abs(ddx) <= cfg.up_tol:
        return ("UP",)
    return None


def fight_step(s, env, cfg, mem, f):
    ram = env.get_ram()
    st = s.state
    sx, sy, pose = st.samus_x, st.samus_y, st.pose
    dx, dy = sw(ram, 0x0F7A), sw(ram, 0x0F7E)
    if mem.first:
        mem.px, mem.py, mem.first = dx, dy, False
    mem.vx, mem.vy = dx - mem.px, dy - mem.py
    mem.px, mem.py = dx, dy
    func = w(ram, 0x0FA8)
    phase = classify(func)
    if phase != mem.phase:
        mem.goop_shot_done = False
        mem.phase = phase
    charge = w(ram, 0x0CD0)
    grounded = st.vertical_direction == 0
    fr = bool(w(ram, 0x0A1E) & 0x08)
    face = "RIGHT" if dx > sx else "LEFT"
    facing_ok = (face == "RIGHT") == fr
    btn = []
    reason = ""
    if phase in ("grab",) or pose in (236, 237, 238, 239, 240, 186, 187, 188, 189, 190, 191):
        mem.mash += 1
        btn = ["LEFT"] if mem.mash % 2 else ["RIGHT"]
        reason = "mash"
    elif phase in ("goop", "chase"):
        if is_morphed(pose):
            btn = ["UP"]
            reason = "unmorph"
        elif not mem.goop_shot_done and charge >= CHARGE_FULL:
            aim = alignment(cfg, sx, sy, dx, dy)
            if aim is not None and facing_ok and pose in POSE_AIM[(face, aim)] and mem.x_prev:
                btn = list(aim)
                mem.goop_shot_done = True
                mem.releases += 1
                reason = "goop_release"
            else:
                btn = ["X", *(aim or ())] + ([face] if not facing_ok else [])
                reason = "goop_aim"
        else:
            mem.goop_shot_done = True
            btn = ([face] if not facing_ok else []) + (["X"] if f % cfg.goop_fire_period == 0 else [])
            reason = "goop_pop"
    else:
        threat = None
        for t in range(cfg.lookahead):
            qx, qy = dx + mem.vx * t, dy + mem.vy * t
            if abs(qx - sx) < cfg.near_x and 0 <= sy - qy < cfg.near_y:
                threat = t
                break
        aim = alignment(cfg, sx, sy, dx, dy)
        if threat is not None:
            if (charge >= CHARGE_FULL and aim is not None and mem.x_prev and facing_ok
                    and pose in POSE_AIM[(face, aim)]):
                btn = list(aim)
                reason = "release_then_dodge"
                mem.releases += 1
            elif not is_morphed(pose) and grounded:
                if f - mem.down_prev >= 5:
                    btn = ["DOWN"]
                    mem.down_prev = f
                reason = "morph_dodge"
            else:
                reason = "hold_morph"
        elif is_morphed(pose):
            btn = ["UP"]
            reason = "unmorph"
        elif (charge >= CHARGE_FULL and aim is not None and mem.x_prev and facing_ok
              and pose in POSE_AIM[(face, aim)]):
            btn = list(aim)
            reason = "release"
            mem.releases += 1
        else:
            btn = ["X"]
            approaching = (dx < sx and mem.vx > 0) or (dx > sx and mem.vx < 0)
            if charge >= CHARGE_FULL - 20 and -60 < dx < 572:
                if not facing_ok:
                    btn.append(face)
                pre = aim if aim is not None else (("R",) if dy < sy - 60 else ())
                btn += list(pre)
            elif abs(sx - cfg.home_x) > cfg.home_tol and grounded:
                btn.append("RIGHT" if sx < cfg.home_x else "LEFT")
            reason = "charge"
    mem.x_prev = "X" in btn
    s.step(act(*btn))
    return reason, func, dx, dy
