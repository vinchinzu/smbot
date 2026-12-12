"""Chunk C2 (Rows 49-65): X-Ray Scope detour, Red Tower descent, and Kraid split.

Route-defining Sniq Any% (#3653M) KRDP sequence:
- Rows 49-52: Red Tower yellow door -> Fireflea Room (dark) -> X-Ray Scope
  pickup (``0x8000``) -> Fireflea return -> Red Tower.
- Rows 53-58: Red Tower -> Bat Room -> Below Spazer -> West/Glass/East Tunnel
  -> Warehouse Entrance.
- Rows 59-65: Warehouse -> Baby Kraid -> Kraid's Eye Door -> Kraid Quick Kill
  -> Varia Suit pickup (``0x0001``) -> Kraid's Room.
"""

from __future__ import annotations

from super_metroid.ram import ADDR_COLLECTED_ITEMS, SuperMetroidState, parse_env_state
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.sniq_any.slices import (
    FAST_CHORDS,
    follow_pickup_leg,
    follow_sniq_leg,
)

ROOM_RED_TOWER = 0xA253
ROOM_FIREFLEA = 0xA293
ROOM_XRAY = 0xA2CE
ROOM_BAT = 0xA3DD
ROOM_BELOW_SPAZER = 0xA408
ROOM_WEST_TUNNEL = 0xCF54
ROOM_GLASS_TUNNEL = 0xCEFB
ROOM_EAST_TUNNEL = 0xCF80
ROOM_WAREHOUSE_ENTRANCE = 0xA6A1
ROOM_WAREHOUSE_ZEELA = 0xA471
ROOM_WAREHOUSE_KIHUNTER = 0xA4DA
ROOM_BABY_KRAID = 0xA521
ROOM_KRAID_EYE = 0xA56B
ROOM_KRAID = 0xA59F
ROOM_VARIA = 0xA6E2

_CHORDS = FAST_CHORDS + ("D+L", "D+R")


def _accept(room: int, door: int, *, check=None):
    def _pred(env) -> bool:
        st = parse_env_state(env, mode="nav")
        if st.room_id != room or st.door_def_ptr != door or st.health < 1:
            return False
        return True if check is None else bool(check(st))
    return _pred


def play_r49_red_tower_to_fireflea(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 49, ROOM_RED_TOWER, ROOM_FIREFLEA, "sniq_r49_red_tower_to_fireflea",
        width=96, per_cell=10, chords=_CHORDS, extra_max_frames=160,
        accept=_accept(ROOM_FIREFLEA, 0x9036),
    )


def play_r50_fireflea_to_xray(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 50, ROOM_FIREFLEA, ROOM_XRAY, "sniq_r50_fireflea_to_xray",
        width=96, per_cell=10, chords=_CHORDS, extra_max_frames=160,
        accept=_accept(ROOM_XRAY, 0x905A),
    )


def play_r51_xray_pickup(session: ControllerSession) -> SuperMetroidState:
    return follow_pickup_leg(
        session, 51, ROOM_XRAY, ROOM_FIREFLEA, "sniq_r51_xray_pickup",
        pickup_addr=ADDR_COLLECTED_ITEMS, pickup_rise=0x8000,
        approach_width=90, exit_width=96, chords=_CHORDS,
        accept=_accept(ROOM_FIREFLEA, 0x9072, check=lambda st: bool(st.collected_items & 0x8000)),
    )


def play_r52_fireflea_to_red_tower(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 52, ROOM_FIREFLEA, ROOM_RED_TOWER, "sniq_r52_fireflea_to_red_tower",
        width=96, per_cell=10, chords=_CHORDS, extra_max_frames=160,
        accept=_accept(ROOM_RED_TOWER, 0x9066),
    )


def play_r53_red_tower_to_bat(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 53, ROOM_RED_TOWER, ROOM_BAT, "sniq_r53_red_tower_to_bat",
        width=88, per_cell=8, chords=_CHORDS, extra_max_frames=140,
        accept=_accept(ROOM_BAT, 0x9042),
    )


def play_r54_bat_to_below_spazer(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 54, ROOM_BAT, ROOM_BELOW_SPAZER, "sniq_r54_bat_to_below_spazer",
        width=72, per_cell=8, chords=_CHORDS,
        accept=_accept(ROOM_BELOW_SPAZER, 0x9102),
    )


def play_r55_below_spazer_to_west_tunnel(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 55, ROOM_BELOW_SPAZER, ROOM_WEST_TUNNEL, "sniq_r55_below_spazer_to_west_tunnel",
        width=80, per_cell=8, chords=_CHORDS,
        accept=_accept(ROOM_WEST_TUNNEL, 0x911A),
    )


def play_r56_west_tunnel_to_glass(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 56, ROOM_WEST_TUNNEL, ROOM_GLASS_TUNNEL, "sniq_r56_west_tunnel_to_glass",
        width=64, per_cell=8, chords=_CHORDS,
        accept=_accept(ROOM_GLASS_TUNNEL, 0xA360),
    )


def play_r57_glass_to_east_tunnel(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 57, ROOM_GLASS_TUNNEL, ROOM_EAST_TUNNEL, "sniq_r57_glass_to_east_tunnel",
        width=64, per_cell=8, chords=_CHORDS,
        accept=_accept(ROOM_EAST_TUNNEL, 0xA348),
    )


def play_r58_east_tunnel_to_warehouse(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 58, ROOM_EAST_TUNNEL, ROOM_WAREHOUSE_ENTRANCE, "sniq_r58_east_tunnel_to_warehouse",
        width=64, per_cell=8, chords=_CHORDS,
        accept=_accept(ROOM_WAREHOUSE_ENTRANCE, 0xA384),
    )


def play_r59_warehouse_to_zeela(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 59, ROOM_WAREHOUSE_ENTRANCE, ROOM_WAREHOUSE_ZEELA, "sniq_r59_warehouse_to_zeela",
        width=80, per_cell=8, chords=_CHORDS,
        accept=_accept(ROOM_WAREHOUSE_ZEELA, 0x923A),
    )


def play_r60_zeela_to_kihunter(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 60, ROOM_WAREHOUSE_ZEELA, ROOM_WAREHOUSE_KIHUNTER, "sniq_r60_zeela_to_kihunter",
        width=88, per_cell=8, chords=_CHORDS,
        accept=_accept(ROOM_WAREHOUSE_KIHUNTER, 0x9156),
    )


def play_r61_kihunter_to_baby_kraid(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 61, ROOM_WAREHOUSE_KIHUNTER, ROOM_BABY_KRAID, "sniq_r61_kihunter_to_baby_kraid",
        width=80, per_cell=8, chords=_CHORDS,
        accept=_accept(ROOM_BABY_KRAID, 0x917A),
    )


def play_r62_baby_kraid_to_eye(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 62, ROOM_BABY_KRAID, ROOM_KRAID_EYE, "sniq_r62_baby_kraid_to_eye",
        width=88, per_cell=8, chords=_CHORDS,
        accept=_accept(ROOM_KRAID_EYE, 0x919E),
    )


def play_r63_eye_to_kraid(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 63, ROOM_KRAID_EYE, ROOM_KRAID, "sniq_r63_eye_to_kraid",
        width=80, per_cell=8, chords=_CHORDS,
        accept=_accept(ROOM_KRAID, 0x91B6),
    )


def play_r64_kraid_quick_kill(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 64, ROOM_KRAID, ROOM_VARIA, "sniq_r64_kraid_quick_kill",
        width=100, per_cell=10, chords=_CHORDS, extra_max_frames=260, stall=240,
        accept=_accept(ROOM_VARIA, 0x91DA),
    )


def play_r65_varia_pickup(session: ControllerSession) -> SuperMetroidState:
    return follow_pickup_leg(
        session, 65, ROOM_VARIA, ROOM_KRAID, "sniq_r65_varia_pickup",
        pickup_addr=ADDR_COLLECTED_ITEMS, pickup_rise=0x0001,
        approach_width=64, exit_width=72, chords=_CHORDS,
        accept=_accept(ROOM_KRAID, 0x9252, check=lambda st: bool(st.collected_items & 0x0001)),
    )


__all__ = [
    "play_r49_red_tower_to_fireflea",
    "play_r50_fireflea_to_xray",
    "play_r51_xray_pickup",
    "play_r52_fireflea_to_red_tower",
    "play_r53_red_tower_to_bat",
    "play_r54_bat_to_below_spazer",
    "play_r55_below_spazer_to_west_tunnel",
    "play_r56_west_tunnel_to_glass",
    "play_r57_glass_to_east_tunnel",
    "play_r58_east_tunnel_to_warehouse",
    "play_r59_warehouse_to_zeela",
    "play_r60_zeela_to_kihunter",
    "play_r61_kihunter_to_baby_kraid",
    "play_r62_baby_kraid_to_eye",
    "play_r63_eye_to_kraid",
    "play_r64_kraid_quick_kill",
    "play_r65_varia_pickup",
]
