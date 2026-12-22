"""Farm atlas: every enemy on the route with its drop table, next to what the record gains.

Reads a gap report (``prkd_wr.csv`` from the WR comparison) and sm-json-data's
room and enemy files; writes one Markdown table per route row. It prints the
facts a resource search needs: which kills can drop what, which pipe enemies
respawn, and where the record ends a room with more than it entered with
(drops or items) that we do not.

    uv run python snes/super_metroid/scripts/farm_atlas.py \
        recordings/review/prkd_v11_pass2_clean/prkd_wr.csv docs/research/prkd_farm_atlas.md \
        --bank prkd_v12_rows --rows 12-104

With ``--bank`` it also replays each banked row and lists every drop the tape
spawns, and whether Samus took it or let it despawn: the kills we already
make and do not cash.
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "refs" / "sm-json-data"
PIPE_BUGS = {"Zeb", "Zebbo", "Gamet", "Geega", "Zoa"}  # respawn from their pipe while Samus is near
RES = ("E", "M", "S", "PB")


def _rooms() -> dict[str, dict]:
    out = {}
    for f in glob.glob(str(DATA / "region" / "**" / "*.json"), recursive=True):
        try:
            d = json.loads(Path(f).read_text())
        except (OSError, ValueError):
            continue
        if "roomAddress" in d:
            out[d["name"]] = d
    return out


def _enemies() -> dict[str, dict]:
    d = json.loads((DATA / "enemies" / "main.json").read_text())
    return {e["name"]: e for e in d["enemies"]}


def _res(text: str) -> tuple[int, ...]:
    return tuple(int(v) for v in text.split("/"))


ITEM_GAIN = {"E": 100, "M": 5, "S": 5, "PB": 5}  # one tank or one expansion


def _gain(entry: str, exit_: str, *, drops_only: bool = False) -> str:
    """Net gain per resource; ``drops_only`` drops item-sized gains (item rooms)."""
    a, b = _res(entry), _res(exit_)
    parts = [f"+{y - x} {k}" for k, x, y in zip(RES, a, b)
             if y > x and not (drops_only and y - x == ITEM_GAIN[k])]
    return " ".join(parts) or "-"


def _drops(e: dict | None) -> str:
    if not e or not e.get("drops"):
        return "?"
    d = e["drops"]
    if d.get("noDrop", 0) >= 102:
        return "none"
    keys = (("super", "S"), ("missile", "M"), ("powerBomb", "PB"), ("bigEnergy", "bigE"), ("smallEnergy", "smallE"))
    return " ".join(f"{tag}:{d[k]:g}" for k, tag in keys if d.get(k))


_ENV = None
_BANK = None
_KIND = "E M S PB".split()


def _scan_init(bank: str) -> None:
    global _ENV, _BANK
    from super_metroid.splice.bank import _env, bank_dir

    _ENV, _BANK = _env(), bank_dir(bank)


def _scan_row(row: int) -> tuple[int, list[str]]:
    """Replay one banked row; every drop it spawns, taken or left (read-only RAM)."""
    import numpy as np
    from retro_harness.env import read_state_bytes
    from super_metroid.routes.skills.beam import live_drops
    from super_metroid.splice.bank import _load, entry_path, row_path

    env = _ENV
    _load(env, read_state_bytes(entry_path(_BANK, row)))
    tape = np.load(row_path(_BANK, row))
    u16 = lambda r, a: int(r[a]) | (int(r[a + 1]) << 8)  # noqa: E731
    addrs = (0x09C2, 0x09C6, 0x09CA, 0x09CE)
    live: dict[tuple[int, int, int], tuple[int, int, int]] = {}
    out: list[str] = []
    prev = [u16(env.get_ram(), a) for a in addrs]
    for f, act in enumerate(tape, 1):
        env.em.set_button_mask(act, 0)
        env.em.step()
        r = env.get_ram()
        have = [u16(r, a) for a in addrs]
        now = {(d[0], d[1], d[2]) for d in live_drops(r, include_enemy_drops=True)}
        for k in now - live.keys():
            live[k] = (f, u16(r, 0x0AF6), u16(r, 0x0AFA))
        for k in list(live.keys() - now):
            if have[k[0]] <= prev[k[0]]:
                f0, sx, sy = live[k]
                out.append(f"{_KIND[k[0]]} at ({k[1]},{k[2]}) f{f0}-{f}, Samus at ({sx},{sy}) when it fell")
            del live[k]
        prev = have
    for k, (f0, sx, sy) in live.items():
        out.append(f"{_KIND[k[0]]} at ({k[1]},{k[2]}) f{f0}, still there at the door")
    return row, out


def scan_left_drops(bank: str, rows: list[int], jobs: int = 12) -> dict[int, list[str]]:
    with Pool(jobs, initializer=_scan_init, initargs=(bank,)) as pool:
        return dict(pool.map(_scan_row, rows, chunksize=1))


def _zeni_farm_summary(row_num: int, zeni: dict) -> str:
    """Format 14-VOD ShinyZeni pickup frequencies (e.g. '14/14 PB (+2), 8/13 E (+5)')."""
    st = zeni.get(row_num)
    if st is None:
        return "-"
    parts = []
    for k, hits, med in zip(RES, st.farm_hits, st.got_median):
        if hits > 0:
            tag = f"{hits}/{st.runs} {k}"
            if med > 0:
                tag += f" (+{med:g})"
            parts.append(tag)
    return ", ".join(parts) or "-"


def main(csv_path: str, out_path: str, bank: str | None = None, rows: list[int] | None = None) -> None:
    from super_metroid.routes.economy import load_zeni_ledger

    rooms, enemies = _rooms(), _enemies()
    zeni = load_zeni_ledger()
    rows_csv = list(csv.DictReader(open(csv_path)))
    lines = [
        "# PRKD farm atlas",
        "",
        f"Generated by `scripts/farm_atlas.py` from `{csv_path}`, `zeni_ammo_ledger.csv` (14 VODs), and sm-json-data.",
        "Drops are weights out of 102 per kill (S Super, M Missile, PB, bigE 20",
        "and smallE 5 energy); a kill only rolls kinds Samus is not full of, and",
        "under 30 HP only energy. Pipe enemies respawn while Samus stays near.",
        "\"Record gains\" is exit minus entry. The first table drops +100 E and",
        "+5 M/S/PB in item rooms (an item, not a drop) and pairs each row with",
        "14-VOD ShinyZeni pickup frequencies so consistent route farms stand out.",
        "",
        "## Where the record gains (or 14-VOD Zeni farms) and we do not",
        "",
        "| Row | Room | Record gains | Zeni 14-VOD farms | We gain | Kills that can pay |",
        "|---|---|---|---|---|---|",
    ]
    body: list[str] = []
    for r in rows_csv:
        row_num = int(r["row"])
        room = rooms.get(r["name"], {})
        has_item = any(n.get("nodeType") == "item" for n in room.get("nodes", []))
        wr_g, our_g = _gain(r["wr_entry"], r["wr_exit"]), _gain(r["entry"], r["exit"])
        kills = []
        for grp in room.get("enemies", []):
            name = grp["enemyName"]
            e = enemies.get(name)
            hp = e.get("hp") if e else "?"
            pipe = " (pipe)" if name in PIPE_BUGS else ""
            kills.append(f"{name}{pipe} x{grp.get('quantity', 1)} hp{hp}: {_drops(e)}")
        kill_txt = "<br>".join(kills) or "-"
        tag = " (item)" if has_item else ""
        wr_d = _gain(r["wr_entry"], r["wr_exit"], drops_only=has_item)
        our_d = _gain(r["entry"], r["exit"], drops_only=has_item)
        zf = _zeni_farm_summary(row_num, zeni)
        zst = zeni.get(row_num)
        zeni_regular = bool(zst and any(h >= max(1, zst.runs // 2) for h in zst.farm_hits) and not has_item)
        if (wr_d != "-" and wr_d != our_d) or (zeni_regular and our_d == "-"):
            payers = [k for k in kills if "none" not in k]
            lines.append(f"| {row_num} | {r['name']} | {wr_d} | {zf} | {our_d} | {'<br>'.join(payers) or '-'} |")
        body.append(
            f"| {row_num} | {r['name']}{tag} | {r['wr_entry']} → {r['wr_exit']} | "
            f"{r['entry']} → {r['exit']} | {wr_g} | {zf} | {our_g} | {kill_txt} |"
        )
    if bank:
        left = scan_left_drops(bank, rows or [])
        names = {int(r["row"]): r["name"] for r in rows_csv}
        lines += [
            "",
            f"## Drops our tapes spawn and leave (`{bank}`)",
            "",
            "Each line is a kill the row already makes whose drop despawned untaken.",
            "",
            "| Row | Room | Left behind |",
            "|---|---|---|",
        ]
        lines += [f"| {n} | {names.get(n, '?')} | {'<br>'.join(v)} |" for n, v in sorted(left.items()) if v]
    lines += [
        "",
        "## Every row",
        "",
        "| Row | Room | Record E/M/S/PB | Ours E/M/S/PB | Record gains | Zeni 14-VOD farms | We gain | Enemies: drops |",
        "|---|---|---|---|---|---|---|---|",
        *body,
        "",
    ]
    Path(out_path).write_text("\n".join(lines))
    print(f"wrote {out_path}: {len(rows_csv)} rows")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("csv")
    ap.add_argument("out")
    ap.add_argument("--bank", help="also scan this bank's rows for drops left behind")
    ap.add_argument("--rows", default="1-202", help="row range for --bank, e.g. 12-104")
    a = ap.parse_args()
    lo, _, hi = a.rows.partition("-")
    main(a.csv, a.out, a.bank, list(range(int(lo), int(hi or lo) + 1)))
