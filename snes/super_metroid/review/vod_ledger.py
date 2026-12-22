"""Ammo and drop ledger from ShinyZeni's Any% VODs: what each room spends and farms.

``extract`` reads every VOD's HUD at 30 fps (energy, E-tanks, missiles, Supers,
power bombs) and keeps each change of the bottom room-time ticker. ``report``
OCRs the ticker, aligns the rooms to the 202-row PRKD route, and writes the
per-run, per-room ledger and its spread across runs.

    uv run python -m super_metroid.review.vod_ledger extract
    uv run python -m super_metroid.review.vod_ledger report --rows 53-122

HUD digits are read by a small classifier trained on one run whose HUD was
already read and checked frame by frame. Only collected drops show on the HUD; a
drop left to despawn is not seen.
"""

from __future__ import annotations

import argparse
import csv
import difflib
import json
import os
import re
import statistics
import subprocess
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import Pool, get_context
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")  # one process per VOD; before numpy loads

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from super_metroid.paths import GAME_DIR  # noqa: E402

YT = GAME_DIR / "refs" / "yt_reference"
ROUTE_CSV = GAME_DIR / "docs" / "routes" / "PRKD_WR_ROOMS.csv"
OUT = GAME_DIR / "docs" / "research"
_DEFAULT_OURS_CANDIDATES = (
    GAME_DIR / "recordings" / "review" / "prkd_v12_pass3_clean" / "prkd_wr.csv",
    GAME_DIR / "recordings" / "review" / "prkd_v11_pass2_clean" / "prkd_wr.csv",
)
OURS_CSV = next((p for p in _DEFAULT_OURS_CANDIDATES if p.exists()), _DEFAULT_OURS_CANDIDATES[0])

FPS = 30
REF_VOD = "GigbkkRLxFM"  # its catalog game box defines the canonical HUD
LABEL_VOD = "dbDYK6db_uo"  # has verified per-frame HUD reads: trains the digit classifier
BOXES = {"dbDYK6db_uo": [326, 24, 1268, 964], "NmMx9s-77Qo": [202, 2, 877, 670]}

# Canonical HUD: the top 160x36 SNES pixels at 2x.
HUD_W, HUD_H = 320, 72
CELL_X = [96, 112, 160, 176, 192, 224, 240, 272, 288]  # E10 E1 | M100 M10 M1 | S10 S1 | PB10 PB1
CELL_Y, CELL = 48, 16
TANK_X = [16, 32, 48, 64]
ANCHORS = ((10, 46, 82, 64), (268, 8, 312, 46))  # "ENERGY" label, PB icon (x0, y0, x1, y1)
# Digits a column can show on this route: under 40 missiles, under 20 Supers and power bombs.
ALLOWED = [range(10), range(10), range(1), range(4), range(10), range(2), range(10), range(2), range(10)]
BAND = (44, 68, 4, 312)  # HUD rows/cols kept for reading: ENERGY label and every digit
TANKS = (34, 46, 16, 80)
TICKER = {1920: (304, 1018, 1050, 52), 1280: (202, 678, 700, 35)}
OUT_W, TICK_H, PLAY_H = 1050, 52, 56


def vods() -> dict[str, dict]:
    """Every local ShinyZeni VOD: path, game box, label."""
    cat = json.loads((YT / "zeni_sub41_catalog.json").read_text())["vods"]
    out = {v["video_id"]: {"box": v["game_box"], "label": v["label"]} for v in cat}
    out["dbDYK6db_uo"] = {"box": BOXES["dbDYK6db_uo"], "label": "ShinyZeni 40:36"}
    out["NmMx9s-77Qo"] = {"box": BOXES["NmMx9s-77Qo"], "label": "ShinyZeni 40:22 WR"}
    for vid, v in out.items():
        v["path"] = YT / vid / "video" / f"{vid}.mp4"
    return {k: v for k, v in out.items() if v["path"].exists()}


def _probe(path: Path) -> tuple[int, int]:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    w, h = r.stdout.strip().split(",")[:2]
    return int(w), int(h)


def _frame(path: Path, t: float) -> np.ndarray:
    """One BGR frame at ``t`` seconds (ffmpeg: OpenCV cannot decode every VOD codec)."""
    w, h = _probe(path)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.4f}", "-i", str(path), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True).stdout
    if len(raw) != w * h * 3:
        raise RuntimeError(f"no frame at {t}s in {path}")
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3)


def _warp(frame: np.ndarray, box) -> np.ndarray:
    """Frame -> canonical HUD for a game box (x, y, w, h) of the 256x224 picture."""
    x, y, w, h = box
    part = frame[round(y) : round(y + h * 36 / 224), round(x) : round(x + w * 160 / 256)]
    return cv2.resize(part, (HUD_W, HUD_H), interpolation=cv2.INTER_AREA)


def reference_hud() -> np.ndarray:
    return _warp(_frame(vods()[REF_VOD]["path"], 1100), vods()[REF_VOD]["box"])


def calibrate(vid: str, ref_hud: np.ndarray | None = None) -> tuple[list[float], float]:
    """Refine a VOD's game box against the reference HUD's static art."""
    info = vods()[vid]
    ref_hud = reference_hud() if ref_hud is None else ref_hud
    x, y, w, h = info["box"]
    frames = [_frame(info["path"], t) for t in (700, 1100, 1500)]
    best = (-9.0, info["box"])
    for kx in np.arange(0.955, 1.046, 0.005):
        for ky in np.arange(0.955, 1.046, 0.005):
            sx, sy = w * kx / 256, h * ky / 224  # video px per SNES px
            score, shifts = 0.0, []
            for f in frames:
                m = np.float32([[2 / sx, 0, -2 * x / sx + 12], [0, 2 / sy, -2 * y / sy + 12]])
                big = cv2.warpAffine(f, m, (HUD_W + 24, HUD_H + 24), flags=cv2.INTER_LINEAR)
                peak = []
                for x0, y0, x1, y1 in ANCHORS:
                    r = cv2.matchTemplate(big[y0 : y1 + 24, x0 : x1 + 24], ref_hud[y0:y1, x0:x1], cv2.TM_CCOEFF_NORMED)
                    peak.append(r)
                both = peak[0][: peak[1].shape[0], : peak[1].shape[1]] + peak[1][: peak[0].shape[0], : peak[0].shape[1]]
                _, v, _, loc = cv2.minMaxLoc(both)
                score += v / 6
                shifts.append((loc[0] - 12, loc[1] - 12))
            if score > best[0]:
                dx, dy = np.median(shifts, axis=0)
                best = (score, [x + dx * sx / 2, y + dy * sy / 2, w * kx, h * ky])
    return [float(v) for v in best[1]], float(best[0])


# --- extraction ------------------------------------------------------------


def extract_one(args) -> str:
    vid, ref_hud, limit = args
    info = vods()[vid]
    box, score = calibrate(vid, ref_hud)
    width = _probe(info["path"])[0]
    x, y, w, h = box
    tx, ty, tw, th = TICKER[width]
    graph = (
        f"[0:v]fps={FPS},split=3[a][b][c];"
        f"[a]crop={round(w * 160 / 256)}:{round(h * 36 / 224)}:{round(x)}:{round(y)}:exact=1,"
        f"scale={HUD_W}:{HUD_H}:flags=area,pad={OUT_W}:{HUD_H}:0:0[hud];"
        f"[b]crop={tw}:{th}:{tx}:{ty}:exact=1,scale={OUT_W}:{TICK_H}[tick];"
        f"[c]crop={round(w)}:{round(h * 180 / 224)}:{round(x)}:{round(y + h * 40 / 224)},"
        f"scale=64:{PLAY_H}:flags=area,pad={OUT_W}:{PLAY_H}:0:0[play];"
        "[hud][tick][play]vstack=3,format=rgb24"
    )
    cmd = ["ffmpeg", "-v", "error", "-threads", "3"]
    if limit:
        cmd += ["-t", str(limit)]
    cmd += ["-i", str(info["path"]), "-filter_complex", graph, "-f", "rawvideo", "-"]
    height = HUD_H + TICK_H + PLAY_H
    size = OUT_W * height * 3
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=size * 4)

    # A HUD is kept only when it differs from the last kept one; ``state`` maps frames to them.
    bands, tanks, state, ticks, tick_frames = [], [], [], [], []
    last = None
    tick_mask, pending, age = None, None, 0
    i = 0
    while True:
        buf = proc.stdout.read(size)
        if len(buf) < size:
            break
        f = np.frombuffer(buf, np.uint8).reshape(height, OUT_W, 3)
        band = cv2.cvtColor(f[BAND[0] : BAND[1], BAND[2] : BAND[3]], cv2.COLOR_RGB2GRAY)
        tank = f[TANKS[0] : TANKS[1], TANKS[2] : TANKS[3]]
        now = np.concatenate([band[2:20].ravel(), tank.ravel()]).astype(np.int16)  # rows 46-64: HUD only
        if last is None or np.abs(now - last).max() > 45:
            last = now
            bands.append(band.copy())
            tanks.append(tank.copy())
        state.append(len(bands) - 1)

        tick = f[HUD_H : HUD_H + TICK_H]
        mask = tick.min(axis=2) > 165
        if tick_mask is None or np.count_nonzero(mask ^ tick_mask) > 220:
            tick_mask, pending, age = mask, i, 0
        elif pending is not None:
            age += 1
            if age >= 5:  # settled: keep it
                ticks.append(cv2.imencode(".png", cv2.cvtColor(tick, cv2.COLOR_RGB2BGR))[1])
                tick_frames.append(pending)
                pending = None
        i += 1
    proc.wait()

    out = YT / vid / "ledger"
    out.mkdir(exist_ok=True)
    np.savez_compressed(
        out / "hud.npz", bands=np.array(bands), tanks=np.array(tanks), state=np.array(state, np.int32),
        box=box, score=score, tick_frames=np.array(tick_frames), tick_sizes=np.array([len(t) for t in ticks]),
        tick_png=np.concatenate(ticks) if ticks else np.zeros(0, np.uint8),
    )
    return f"{vid}: {i} frames, calib {score:.2f}, {len(bands)} HUD states, {len(ticks)} ticker states"


# --- reading ---------------------------------------------------------------


def _norm(v: np.ndarray) -> np.ndarray:
    v = v - v.mean(axis=-1, keepdims=True)
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-6)


def _windows(bands: np.ndarray, col: int, pad: int) -> np.ndarray:
    y, x = CELL_Y - BAND[0], CELL_X[col] - BAND[2]
    return bands[:, y - pad : y + CELL + pad, x - pad : x + CELL + pad]


def _net():
    from torch import nn

    return nn.Sequential(
        nn.Conv2d(1, 24, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
        nn.Conv2d(24, 48, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
        nn.Flatten(), nn.Linear(48 * 5 * 5, 96), nn.ReLU(), nn.Dropout(0.2), nn.Linear(96, 10),
    )


def _standard(x):
    return (x - x.mean(dim=(2, 3), keepdim=True)) / (x.std(dim=(2, 3), keepdim=True) + 4.0)


def train_digits(path: Path) -> None:
    """Fit the HUD digit classifier on the run whose HUD was already read and checked at 60 fps.

    Captures differ in filter, scale and a pixel or two of offset, so training jitters all three.
    """
    import torch
    import torch.nn.functional as F

    z = np.load(YT / LABEL_VOD / "ledger" / "hud.npz")
    lab = np.load(YT / LABEL_VOD / "inputs" / "hud_60fps.npz", allow_pickle=True)
    bands, state = z["bands"], z["state"]
    vals = np.stack([lab[k] for k in ("energy_digits", "missiles", "supers", "power_bombs")], 1)
    ok = lab["hud_valid"] == 1
    picked: dict[int, str] = {}  # HUD state -> the nine digits it shows
    for i in range(3, min(len(state), len(vals) // 2 - 3)):
        span = slice(2 * i - 4, 2 * i + 5)
        if state[i] not in picked and ok[span].all() and (vals[span] == vals[2 * i]).all():
            e, m, s, pb = vals[2 * i]
            if min(e, m, s, pb) >= 0:
                picked[state[i]] = f"{e:02d}{m:03d}{s:02d}{pb:02d}"
    states = np.array(sorted(picked))
    xs = np.concatenate([_windows(bands[states], c, 4) for c in range(9)])
    ys = np.array([int(picked[st][c]) for c in range(9) for st in states])
    rng = np.random.default_rng(0)
    keep = np.concatenate([rng.permutation(np.flatnonzero(ys == d))[:6000] for d in range(10)])
    per_digit = np.bincount(ys[keep], minlength=10)
    x = torch.from_numpy(xs[keep].astype(np.float32)).unsqueeze(1)
    y = torch.from_numpy(ys[keep])
    weight = torch.from_numpy((per_digit.mean() / per_digit.clip(1)).astype(np.float32))

    torch.manual_seed(0)
    torch.set_num_threads(16)
    net = _net()
    opt = torch.optim.Adam(net.parameters(), lr=2e-3)
    for epoch in range(12):
        for batch in torch.randperm(len(x)).split(256):
            n = len(batch)
            theta = torch.zeros(n, 2, 3)
            theta[:, 0, 0] = 1 + (torch.rand(n) - 0.5) * 0.14
            theta[:, 1, 1] = 1 + (torch.rand(n) - 0.5) * 0.14
            theta[:, :, 2] = (torch.rand(n, 2) - 0.5) * 2 * (2.5 * 2 / 24)  # up to 2.5 px of 24
            grid = F.affine_grid(theta, [n, 1, 24, 24], align_corners=False)
            img = F.grid_sample(x[batch], grid, padding_mode="border", align_corners=False)
            blur = torch.rand(n, 1, 1, 1) * 0.8
            img = img * (1 - blur) + F.avg_pool2d(img, 3, stride=1, padding=1) * blur
            img = img[:, :, 2:22, 2:22]
            img = _standard(img) + torch.randn_like(img) * 0.08
            loss = F.cross_entropy(net(img), y[batch], weight=weight)
            opt.zero_grad()
            loss.backward()
            opt.step()
        print(f"digit classifier epoch {epoch + 1}: loss {loss.item():.4f} on {len(x)} cells", flush=True)
    torch.save({"state": net.state_dict(), "per_digit": per_digit.tolist()}, path)


def cell_reads(folder: Path, model_path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Most likely digit each column can show and its probability, (states, 9) each, cached."""
    cache = folder / "digits.npz"
    newest = max(model_path.stat().st_mtime, (folder / "hud.npz").stat().st_mtime)
    if cache.exists() and cache.stat().st_mtime >= newest:
        z = np.load(cache)
        return z["digit"], z["prob"]
    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    net = _net()
    net.load_state_dict(torch.load(model_path, weights_only=True)["state"])
    net.eval().to(device)
    bands = np.load(folder / "hud.npz")["bands"]
    digit, prob = np.zeros((len(bands), 9), np.int8), np.zeros((len(bands), 9), np.float32)
    with torch.no_grad():
        for c in range(9):
            for a in range(0, len(bands), 4096):
                win = torch.from_numpy(_windows(bands[a : a + 4096], c, 2).astype(np.float32)).unsqueeze(1)
                p = net(_standard(win.to(device))).softmax(dim=1).cpu().numpy()
                allowed = np.where(np.isin(np.arange(10), ALLOWED[c]), p, -1.0)
                digit[a : a + 4096, c] = allowed.argmax(axis=1)
                prob[a : a + 4096, c] = allowed.max(axis=1)
    np.savez_compressed(cache, digit=digit, prob=prob)
    return digit, prob


def read_hud(z, ref_hud: np.ndarray, digit: np.ndarray, prob: np.ndarray) -> np.ndarray:
    """(frames, 5): energy incl. tanks, missiles, Supers, PBs, label visible; -1 = unreadable."""
    bands, tanks = z["bands"], z["tanks"].astype(np.float32)

    x0, y0, x1, y1 = ANCHORS[0]
    ref = cv2.cvtColor(ref_hud, cv2.COLOR_BGR2GRAY)[y0:y1, x0:x1].astype(np.float32).ravel()
    wide = bands[:, y0 - BAND[0] - 2 : y1 - BAND[0] + 2, x0 - BAND[2] - 4 : x1 - BAND[2] + 4]
    bright = np.percentile(wide, 98, axis=(1, 2))  # screen fades dim the whole HUD; threshold against this
    match = np.full(len(bands), -1.0, np.float32)
    for dy in (0, 2, 4):
        for dx in (0, 2, 4, 6, 8):
            part = wide[:, dy : dy + y1 - y0, dx : dx + x1 - x0].reshape(len(bands), -1).astype(np.float32)
            match = np.maximum(match, _norm(part) @ _norm(ref))
    visible = (match > 0.6) & (bright > 70)

    y = CELL_Y - BAND[0]
    peak = np.stack([bands[:, y : y + CELL, x - BAND[2] : x - BAND[2] + CELL].max(axis=(1, 2)) for x in CELL_X], 1)
    blank = peak < 0.55 * bright[:, None]
    bad = ~blank & (prob < 0.75)

    def number(cols):
        val, gap = np.zeros(len(bands), np.int32), np.zeros(len(bands), bool)
        for c in cols:
            gap |= blank[:, c] & (val > 0)
            val = val * 10 + np.where(blank[:, c], 0, digit[:, c])
        return np.where(visible & ~gap & ~bad[:, cols].any(axis=1), val, -1)

    full = np.zeros(len(bands), np.int32)
    for tx in TANK_X:
        px = tanks[:, :, tx - TANKS[2] + 2 : tx - TANKS[2] + 14].mean(axis=(1, 2))
        r, g, b = px[:, 0], px[:, 1], px[:, 2]
        full += (r > 0.2 * bright) & (np.minimum(r, b) - g > 0.22 * r)
    energy = number([0, 1])
    energy = np.where((energy >= 0) & ~blank[:, 1], full * 100 + energy, -1)
    out = np.stack([energy, number([2, 3, 4]), number([5, 6]), number([7, 8]), visible], axis=1)
    return out[z["state"]].astype(np.int32)


def cmd_extract(a) -> None:
    ref = reference_hud()
    todo = a.vod or list(vods())
    with Pool(min(a.jobs, len(todo))) as pool:
        for line in pool.imap_unordered(extract_one, [(v, ref, a.limit) for v in todo]):
            print(line, flush=True)


# --- report ----------------------------------------------------------------


def _ocr(png: bytes) -> str:
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    white = np.where(img.min(axis=2) > 150, 0, 255).astype(np.uint8)
    white = cv2.resize(white, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    r = subprocess.run(["tesseract", "-", "-", "--psm", "7"], input=cv2.imencode(".png", white)[1].tobytes(),
                       capture_output=True)
    return r.stdout.decode(errors="replace").strip()


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower().replace("'s", ""))


# Overlay (practice-hack) room names that differ from the route's.
ALIASES = {
    "Parlor": "Parlor and Alcatraz", "Elevator To Morph Ball": "Blue Brinstar Elevator Room",
    "Alpha PB Room": "Alpha Power Bomb Room", "Bowling Alley Path": "Pancakes and Wavers Room",
    "West Ocean Between Bowling": "Homing Geemer Room", "Bat Room": "Skree Boost Room",
    "West Tunnel": "West Maridia Tube Tunnel", "Glass Tunnel": "Maridia Tube", "East Tunnel": "Boyon Gate Hall",
    "Hi Jump E-Tank Room": "Hi Jump Energy Tank Room", "Ice Beam Acid Room": "Ice Beam Trippers Room",
    "Worst Room In The Game": "The Worst Room In The Game", "Botwoon E-Tank Room": "Botwoon Energy Tank Room",
    "Pre Draygon Room": "The Precious Room", "Flatroids": "Metroid Room 1", "Walkie-Talkie": "Metroid Room 2",
    "Laser Gun": "Metroid Room 3", "Judgment": "Metroid Room 4", "Blue Hopper Room": "Tourian Hopper Room",
    "Door Stuck": "Tourian Escape Room 1", "Plinko Room": "Tourian Escape Room 2",
    "Tourian Runway": "Tourian Escape Room 3", "Leodox Room": "Tourian Escape Room 4",
}


def parse_ticker(text: str, names: list[str]) -> tuple[str, float | None] | None:
    """'Room Times: <room> | RTA: .. (x.xx sec) | ..' -> (route room name, seconds)."""
    body = re.sub(r"^.*?Times\W*", "", text, count=1)
    head = re.split(r"\s*[|\[\]]\s*|\s+[Il1!]\s+RTA|\s*RTA", body)[0]
    keys = {_key(n): n for n in names} | {_key(a): n for a, n in ALIASES.items() if n in names}
    hit = difflib.get_close_matches(_key(head), list(keys), n=1, cutoff=0.8)
    if not hit:
        return None
    sec = re.search(r"[\(\{](\d+(?:[.,]\d+)?)\s*sec", text)
    return keys[hit[0]], float(sec.group(1).replace(",", ".")) if sec else None


def _rta_sf(text: str) -> float | None:
    """Parse 'RTA: SS:FF' (seconds:frames) to cross-check or back up the parenthesized seconds."""
    m = re.search(r"RTA\W+(\d+)\s*[:'.°;]\s*(\d\d)(?!\d)", text)
    if not m:
        return None
    s, f = int(m.group(1)), int(m.group(2))
    return (s + f / 60.0988) if f < 60 else None


def _pick_rta(pairs: list[tuple[float | None, float | None]]) -> float | None:
    consistent = [s for s, sf in pairs if s is not None and sf is not None and abs(s - sf) <= 0.15]
    if consistent:
        return statistics.mode(consistent)
    secs = [s for s, _ in pairs if s is not None]
    if secs:
        return statistics.mode(secs)
    sfs = [round(sf, 2) for _, sf in pairs if sf is not None]
    return statistics.mode(sfs) if sfs else None


def align(events: list[tuple], route: list[str]) -> dict[int, int]:
    """Route row index -> ticker event index, by longest in-order name match."""
    n, m = len(route), len(events)
    best = np.zeros((n + 1, m + 1), np.int32)
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            v = max(best[i + 1, j], best[i, j + 1])
            if _key(route[i]) == _key(events[j][0]):
                v = max(v, best[i + 1, j + 1] + 1)
            best[i, j] = v
    out, i, j = {}, 0, 0
    while i < n and j < m:
        if _key(route[i]) == _key(events[j][0]) and best[i, j] == best[i + 1, j + 1] + 1:
            out[i] = j
            i, j = i + 1, j + 1
        elif best[i + 1, j] >= best[i, j + 1]:
            i += 1
        else:
            j += 1
    return out


# A change inside these bounds is a shot, hit or pickup; anything larger must hold 1.5 s.
QUICK = ((-90, 50), (-2, 5), (-2, 5), (-2, 5))


def stable_series(hud: np.ndarray) -> np.ndarray:
    """(frames, E M S PB): the last plausible value, debounced per resource."""
    out = np.full((len(hud), 4), -1, np.int32)
    for k, (lo, hi) in enumerate(QUICK):
        cur, prev, run = -1, -1, 0
        for i, v in enumerate(hud[:, k].tolist()):
            if v >= 0:
                run = run + 1 if v == prev else 1
                prev = v
                need = 3 if cur < 0 or lo <= v - cur <= hi else 45
                if run >= need:
                    cur = v
            out[i, k] = cur
    return out


RES = ("E", "M", "S", "PB")


def room_events(series: np.ndarray, a: int, b: int) -> list[tuple[int, str, int]]:
    """(frame offset, resource, delta) for each HUD change in [a, b)."""
    part = series[max(a - 1, 0) : b]
    out = []
    for k, res in enumerate(RES):
        col = part[:, k]
        for i in np.flatnonzero(np.diff(col)) + 1:
            if col[i - 1] >= 0 and col[i] >= 0:
                out.append((int(i), res, int(col[i] - col[i - 1])))
    return sorted(out)


def classify(res: str, delta: int, room: str) -> str:
    """A HUD change as spend, damage, or the pickup it must have been."""
    if delta < 0:
        return "damage" if res == "E" else f"spend_{res}"
    if res == "E":
        if delta >= 90:
            return "tank_or_refill"
        if delta % 20 == 0:
            return f"big_Ex{delta // 20}"
        if delta % 5 == 0:
            return f"small_Ex{delta // 5}"
        return "E_partial"
    unit = {"M": 2, "S": 1, "PB": 1}[res]
    if delta == 5:
        return f"{res}_plus_5"  # an expansion, or drops landing together
    return f"drop_{res}x{delta // unit}" if delta % unit == 0 else f"drop_{res}+{delta}"


def route_rows() -> list[dict]:
    return list(csv.DictReader(ROUTE_CSV.open()))


def ticker_texts(folder: Path, z) -> list[str]:
    """OCR of every kept ticker state, cached next to the extraction (tesseract is the slow part)."""
    cache = folder / "ticker.json"
    if cache.exists() and cache.stat().st_mtime >= (folder / "hud.npz").stat().st_mtime:
        return json.loads(cache.read_text())
    sizes, blob = z["tick_sizes"], z["tick_png"]  # read once: each z[...] access decompresses again
    pngs = [blob[e - s : e].tobytes() for s, e in zip(sizes, np.cumsum(sizes))]
    with ThreadPoolExecutor(min(8, os.cpu_count() or 8)) as pool:
        texts = list(pool.map(_ocr, pngs))
    cache.write_text(json.dumps(texts))
    return texts


def ledger_one(vid: str, route: list[dict], ref_hud: np.ndarray, model_path: Path) -> tuple[list[dict], str]:
    z = np.load(YT / vid / "ledger" / "hud.npz")
    texts = ticker_texts(YT / vid / "ledger", z)
    names = sorted({r["name"] for r in route})
    groups = []  # [room, [(sec, sf), ...], first frame]; the route never repeats a room back to back
    for text, frame in zip(texts, z["tick_frames"]):
        p = parse_ticker(text, names)
        if not p:
            continue
        if not groups or groups[-1][0] != p[0]:
            groups.append([p[0], [], int(frame)])
        groups[-1][1].append((p[1], _rta_sf(text)))
    events = [(room, _pick_rta(pairs), frame) for room, pairs, frame in groups]
    match = align(events, [r["name"] for r in route])
    series = stable_series(read_hud(z, ref_hud, *cell_reads(YT / vid / "ledger", model_path)))
    rows = []
    for i, r in enumerate(route):
        if i not in match:
            continue
        ev = events[match[i]]
        b = ev[2]
        if i - 1 in match:
            a = events[match[i - 1]][2]
        else:  # room before was missed by the ticker: estimate from this room's own time
            a = max(b - int(((ev[1] or 8.0) + 3.0) * FPS), 0)
        entry, exit_ = series[a], series[b]
        if (entry < 0).any() or (exit_ < 0).any():
            continue
        tally = {f"spent_{k}": 0 for k in RES[1:]} | {f"got_{k}": 0 for k in RES} | {"damage": 0}
        log = []
        for off, res, d in room_events(series, a, b):
            kind = classify(res, d, r["name"])
            if d > 0:
                tally[f"got_{res}"] += d
            elif res == "E":
                tally["damage"] -= d
            else:
                tally[f"spent_{res}"] -= d
            log.append(f"{off / FPS:.1f}:{kind}" if res != "E" else f"{off / FPS:.1f}:{kind}({d:+d})")
        rows.append({
            "vod": vid, "row": int(r["row"]), "room": r["name"], "rta_s": ev[1],
            "vod_t": round(a / FPS, 1), "prev_matched": int(i - 1 in match),
            **{f"in_{k}": int(v) for k, v in zip(RES, entry)},
            **{f"out_{k}": int(v) for k, v in zip(RES, exit_)},
            **tally, "events": " ".join(log),
        })
    return rows, f"{vid}: {len(events)} ticker rooms, {len(rows)}/{len(route)} rows"


def drop_misread_times(rows: list[dict]) -> int:
    """Blank a room time under half or over four times the row's median: OCR lost or added a digit."""
    by_row: dict[int, list[float]] = {}
    for r in rows:
        if r["rta_s"]:
            by_row.setdefault(r["row"], []).append(r["rta_s"])
    med = {k: statistics.median(v) for k, v in by_row.items()}
    bad = [r for r in rows if r["rta_s"] and not 0.5 * med[r["row"]] <= r["rta_s"] <= 4 * med[r["row"]]]
    for r in bad:
        r["rta_s"] = None
    return len(bad)


def _spread(vals: list[float], fmt: str = "{:g}") -> str:
    if not vals:
        return "-"
    lo, med, hi = min(vals), statistics.median(vals), max(vals)
    return fmt.format(med) if lo == hi else f"{fmt.format(med)} ({fmt.format(lo)}–{fmt.format(hi)})"


def _stock(rows: list[dict], side: str) -> str:
    return " / ".join(f"{statistics.median(r[f'{side}_{k}'] for r in rows):g}" for k in RES)


def per_run(rows: list[dict], lo: int, hi: int) -> list[str]:
    """One line per VOD over the window: how much each run spent and picked up, and what it paid."""
    local_vods = vods()
    labels = {k: v["label"] for k, v in local_vods.items()}
    median_s = {row: statistics.median(r["rta_s"] for r in rows if r["row"] == row and r["rta_s"])
                for row in {r["row"] for r in rows if r["rta_s"]}}
    md = [
        "## Each run across the window", "",
        f"Sums over rows {lo}–{hi - 1}, then row {hi} on its own. RTA is the sum of room times (no doors).", "",
        "| Run | Rows | Room RTA s | Row " + str(lo) + " s | Leaves it | Spent M/S/PB | Picked up E/M/S/PB | "
        f"Damage | Enters row {hi} | Row {hi} s |",
        "|---|--:|--:|--:|---|---|---|--:|---|--:|",
    ]
    runs: dict[str, dict[int, dict]] = {}
    for r in rows:
        if lo <= r["row"] <= hi:
            runs.setdefault(r["vod"], {})[r["row"]] = r
    stock = lambda r, side: "/".join(str(r[f"{side}_{k}"]) for k in RES) if r else "-"  # noqa: E731
    for vid, got in sorted(runs.items(), key=lambda kv: labels.get(kv[0], kv[0])):
        body = [r for row, r in got.items() if row < hi]
        total = lambda key: sum(r[key] for r in body)  # noqa: E731
        first, last = got.get(lo), got.get(hi)
        md.append(
            f"| {labels.get(vid, vid).replace('ShinyZeni ', '')} | {len(body)} | {sum(r['rta_s'] or median_s.get(r['row'], 0) for r in body):.1f} | "
            f"{first['rta_s'] if first else '-'} | {stock(first, 'out')} | "
            f"{total('spent_M')}/{total('spent_S')}/{total('spent_PB')} | "
            f"{total('got_E')}/{total('got_M')}/{total('got_S')}/{total('got_PB')} | {total('damage')} | "
            f"{stock(last, 'in')} | {last['rta_s'] if last else '-'} |")
    return md + [""]


def _gap_classification_table(by_row: dict[int, list[dict]], ours_full: dict[int, dict], n_runs: int) -> list[str]:
    """Top losses vs WR paired with multi-VOD spread, stock delta, and fastest Zeni VOD timestamp."""
    ranked = []
    for row, g in by_row.items():
        mine = ours_full.get(row)
        if not mine or "frames" not in mine or "wr_f" not in mine:
            continue
        gap = int(mine["frames"]) - int(mine["wr_f"])
        if gap < 45:
            continue
        rtas = [(r["vod"], r["vod_t"], r["rta_s"]) for r in g if r["rta_s"]]
        spread = (max(x[2] for x in rtas) - min(x[2] for x in rtas)) if rtas else 0.0
        kind = "deterministic" if spread <= 1.0 else ("moderate" if spread <= 3.0 else "variable")
        fast = min(rtas, key=lambda x: x[2]) if rtas else None
        clip = f"`{fast[0]}` @{fast[1]:.0f}s ({fast[2]:.2f}s)" if fast else "-"
        ranked.append((gap, row, g[0]["room"], int(mine["frames"]), int(mine["wr_f"]), spread, kind,
                       mine.get("exit", "-"), _stock(g, "out").replace(" / ", "/"), clip))
    if not ranked:
        return []
    ranked.sort(reverse=True)
    md = [
        f"## Ranked gaps vs {n_runs}-VOD spread and fastest Zeni clip",
        "",
        f"Rows losing ≥45f vs WR, tagged by {n_runs}-run Zeni RTA spread (`deterministic` ≤1s, `moderate` ≤3s, `variable` >3s).",
        "Low-spread gaps with matching exit stock are pure movement/trick wins; stock mismatches need upstream economy.",
        "",
        "| Row | Room | Gap f | Ours / WR | Zeni spread | Class | Ours exit | Zeni med exit | Fastest VOD clip |",
        "|--:|---|--:|---:|--:|---|---|---|---|",
    ]
    for gap, row, room, of, wf, spread, kind, oex, zex, clip in ranked[:40]:
        md.append(f"| {row} | {room} | +{gap} | {of} / {wf} | ±{spread:.2f}s | {kind} | {oex} | {zex} | {clip} |")
    return md + [""]


def summarize(rows: list[dict], route: list[dict], lo: int, hi: int, n_runs: int,
              *, ours_csv: Path | None = None) -> str:
    by_row: dict[int, list[dict]] = {}
    for r in rows:
        if lo <= r["row"] <= hi and r["prev_matched"]:
            by_row.setdefault(r["row"], []).append(r)
    ours_path = ours_csv if ours_csv is not None else OURS_CSV
    ours = {int(r["row"]): r for r in route}
    ours_full: dict[int, dict] = {}
    mine_from = "the PRKD_WR_ROOMS v8 ledger"
    if ours_path.exists():
        ours_full = {int(r["row"]): r for r in csv.DictReader(ours_path.open())}
        ours = {k: {"v8_entry": r["entry"], "v8_exit": r["exit"]} for k, r in ours_full.items()}
        mine_from = ours_path.parent.name
    md = [
        "# Zeni ammo and drop ledger",
        "",
        f"Generated by `review/vod_ledger.py` from {n_runs} ShinyZeni Any% VODs (HUD at 30 fps, rooms by the",
        f"overlay ticker). Rows {lo}–{hi} of the PRKD route. Per-run detail: `zeni_ammo_ledger.csv` (all rows).",
        "Cells are median (min–max) across runs. Stock is E / M / S / PB, energy includes tanks.",
        "Only collected drops show on the HUD. A row with fewer than all runs lost a ticker read.",
        f"Ours: {mine_from}.",
        "",
        *per_run(rows, lo, hi),
        *_gap_classification_table(by_row, ours_full, n_runs),
        "## Stock, spend and pickups per room",
        "",
        "| Row | Room | Runs | RTA s | Enter (median) | Leave (median) | Spent M | Spent S | Spent PB | Got E | Got M | Got S | Got PB | Ours in → out |",
        "|--:|---|--:|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in sorted(by_row):
        g = by_row[row]
        cells = [_spread([r[f"spent_{k}"] for r in g]) for k in RES[1:]]
        cells += [_spread([r[f"got_{k}"] for r in g]) for k in RES]
        rta = _spread([r["rta_s"] for r in g if r["rta_s"]], "{:.2f}")
        mine = ours[row]
        md.append(f"| {row} | {g[0]['room']} | {len(g)} | {rta} | {_stock(g, 'in')} | {_stock(g, 'out')} | "
                  + " | ".join(cells) + f" | {mine.get('v8_entry', '')} → {mine.get('v8_exit', '')} |")

    md += ["", "## Farm decisions: rooms where runs differ", "",
           "Rooms where some runs pick up a drop and some do not, or the pickup count varies. For each",
           "resource: median room time and entry stock of the runs that collected it vs those that did not.",
           "A time gap here mixes the farm's cost with that room's ordinary spread.", "",
           "| Row | Room | Resource | Collected in | Entry stock: collected / not | RTA s: collected / not |",
           "|--:|---|---|---|---|---|"]
    for row in sorted(by_row):
        g = [r for r in by_row[row] if r["rta_s"]]
        for k in RES:
            yes = [r for r in g if r[f"got_{k}"] > 0]
            no = [r for r in g if r[f"got_{k}"] == 0]
            if len(yes) < 1 or len(no) < 1:
                continue
            med = lambda rs, key: statistics.median(r[key] for r in rs)  # noqa: E731
            md.append(f"| {row} | {g[0]['room']} | {k} | {len(yes)}/{len(g)} | "
                      f"{med(yes, f'in_{k}'):g} / {med(no, f'in_{k}'):g} | "
                      f"{med(yes, 'rta_s'):.2f} / {med(no, 'rta_s'):.2f} |")

    md += ["", "## Drops collected, by room", "",
           "Pickup events summed over all runs, so `drop_Sx1` (9) means nine single-Super pickups.",
           "`M_plus_5` / `S_plus_5` is an ammo pack, or several drops landing together.", "",
           "| Row | Room | Pickups (count) |", "|--:|---|---|"]
    for row in sorted(by_row):
        tally: dict[str, int] = {}
        for r in by_row[row]:
            for kind in re.findall(r":((?:drop_|big_E|small_E|tank_or_refill|E_partial|M_plus|S_plus|PB_plus)[^ (]*)", r["events"]):
                tally[kind] = tally.get(kind, 0) + 1
        if tally:
            text = ", ".join(f"{k} ({v})" for k, v in sorted(tally.items(), key=lambda kv: -kv[1]))
            md.append(f"| {row} | {by_row[row][0]['room']} | {text} |")
    return "\n".join(md) + "\n"


def _load_csv_rows(path: Path) -> list[dict]:
    int_keys = ("row", "prev_matched", "in_E", "in_M", "in_S", "in_PB", "out_E", "out_M", "out_S", "out_PB",
                "spent_M", "spent_S", "spent_PB", "got_E", "got_M", "got_S", "got_PB", "damage")
    rows = []
    with path.open(newline="") as fh:
        for r in csv.DictReader(fh):
            rec: dict = dict(r)
            for k in int_keys:
                rec[k] = int(r[k])
            rec["rta_s"] = float(r["rta_s"]) if r["rta_s"] else None
            rec["vod_t"] = float(r["vod_t"])
            rows.append(rec)
    return rows


def cmd_report(a) -> None:
    route = route_rows()
    csv_out = OUT / "zeni_ammo_ledger.csv"
    if a.from_csv:
        rows = _load_csv_rows(csv_out)
        n_runs = len({r["vod"] for r in rows})
    else:
        os.environ["OMP_THREAD_LIMIT"] = "1"  # one tesseract per core, not one per core each
        todo = a.vod or [v for v in vods() if (YT / v / "ledger" / "hud.npz").exists()]
        rows = []
        model = YT / "zeni_digit_cnn.pt"
        if a.retrain or not model.exists():
            train_digits(model)
        ref = reference_hud()
        for vid in todo:  # OCR uses every core on its own and the classifier one GPU: before the pool
            ticker_texts(YT / vid / "ledger", np.load(YT / vid / "ledger" / "hud.npz"))
            cell_reads(YT / vid / "ledger", model)
        with get_context("spawn").Pool(min(8, len(todo))) as pool:  # torch is loaded: do not fork
            for got, note in pool.starmap(ledger_one, [(v, route, ref, model) for v in todo]):
                rows += got
                print(note, flush=True)
        print(f"{drop_misread_times(rows)} misread room times blanked", flush=True)
        OUT.mkdir(exist_ok=True)
        with csv_out.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        n_runs = len(todo)
    lo, hi = (int(v) for v in a.rows.split("-"))
    ours_path = Path(a.ours) if a.ours else OURS_CSV
    (OUT / "zeni_ammo_ledger.md").write_text(summarize(rows, route, lo, hi, n_runs, ours_csv=ours_path))
    print(f"wrote {OUT / 'zeni_ammo_ledger.md'} ({n_runs} runs, rows {lo}-{hi}, ours={ours_path.parent.name})", flush=True)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("--vod", action="append")
    e.add_argument("--jobs", type=int, default=8)
    e.add_argument("--limit", type=float, help="seconds of each VOD (smoke test)")
    r = sub.add_parser("report")
    r.add_argument("--vod", action="append")
    r.add_argument("--rows", default="2-202")
    r.add_argument("--retrain", action="store_true", help="refit the digit classifier")
    r.add_argument("--from-csv", action="store_true", help="rebuild markdown from existing zeni_ammo_ledger.csv")
    r.add_argument("--ours", help="path to our prkd_wr.csv for comparison")
    a = p.parse_args()
    {"extract": cmd_extract, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    main()
