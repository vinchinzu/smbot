"""Super Norfair v1.1 HELL Mode RBO Act 6 skills (Forgotten Highway -> Wrecked Ship -> Phantoon Boss #3 -> Crateria).

Zero RAM writes, zero state loads in committed actions, zero illegal opposing
D-pad frames, robust to HEAT: HELL ($09EC == 7, Wrecked Ship 12.0 E/s, Crateria
1.3 E/s) and suitless physics (no Varia, no Gravity Suit).

Route sequence (entering from Act 5 Forgotten Highway at East Ocean 0x94FD):
1. East Ocean (0x94FD -> 0xCBD5): fly/Space-Jump west above water into Electric Death.
2. Electric Death (0xCBD5 -> 0xCB8B): unpowered drop through shot-block floors to Spiky Death.
3. Spiky Death (0xCB8B -> 0xCD5C): fly west over spikes into Sponge Bath.
4. Sponge Bath (0xCD5C -> 0xCAF6): sprint/fly west into WS Main Shaft.
5. WS Main Shaft (0xCAF6 -> 0xCC6F): drop to bottom pit, open green hatch into WS Basement.
6. WS Basement (0xCC6F -> 0xCD13): bomb/PB morph tunnel, 1 Super on Gadora, enter Phantoon.
7. Phantoon Boss #3 (0xCD13 -> 0xCC6F): searched Spazer+Plasma+Super kill + drop sweep + exit left.
8. WS Basement return (0xCC6F -> 0xCAF6): powered morph-tunnel return + Space Jump up ceiling hatch.
9. WS Main Shaft exit (0xCAF6 -> 0xCA08): quick hop left out bottom-left door to WS Entrance.
10. WS Entrance (0xCA08 -> 0x93FE): dash/fly west out to West Ocean.
11. West Ocean (0x93FE -> 0x95FF): fly/sprint west above water to Moat.
12. Moat (0x95FF -> 0x948C): Space Jump west over center pillar straight into Crateria Kihunter.
"""

from __future__ import annotations

from dataclasses import replace

from super_metroid.combat.phantoon import (
    PhantoonSearchConfig,
    play_phantoon_fast_exit,
    play_phantoon_search_fight,
)
from super_metroid.dev.common import env_rom_path
from super_metroid.plm import snapshot_plms
from super_metroid.ram import SuperMetroidState, read_bank7e_wram, read_wram_u16
from super_metroid.routes.controller_common import (
    ensure_beam_ready,
    ensure_morph,
    fast_select_weapon,
    fly_gates,
    hold,
    is_morph,
    require_room,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.room_ids import (
    ROOM_CRATERIA_KIHUNTER,
    ROOM_MOAT,
    ROOM_PHANTOON,
    ROOM_WEST_OCEAN,
    ROOM_WS_BASEMENT,
    ROOM_WS_ENTRANCE,
    ROOM_WS_MAIN,
    ROOM_WS_SPONGE,
)
from super_metroid.routes.rooms.wrecked_ship.phantoon_fight import phantoon_boss_bit_set
from super_metroid.routes.rooms.wrecked_ship.phantoon_leave import play_phantoon_loot_exit
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps

ROOM_EAST_OCEAN = 0x94FD
ROOM_ELECTRIC_DEATH = 0xCBD5
ROOM_SPIKY_DEATH = 0xCB8B
ROOM_WS_ETANK = 0xCC27

_DOOR_SETTLE = 320
_GADORA_ID = 0xDB56
_GADORA_OPEN = 0xD846
_WEST_CHORDS = with_pumps((
    "-", "L", "L+B", "L+A", "L+A+B", "A", "R", "R+A", "D",
    "L+X", "L+A+X", "L+B+X", "L+A+B+X", "X",
))
_EAST_CHORDS = with_pumps((
    "-", "R", "R+B", "R+A", "R+A+B", "A", "L", "L+A", "D",
    "R+X", "R+A+X", "R+B+X", "R+A+B+X", "X",
))


def _tile_addr(row: int, col: int, width: int) -> int:
    return 0x10002 + 2 * (row * width + col)


def _enter_ws(session: ControllerSession, room: int, label: str) -> None:
    require_room(session, room, label)
    st = session.state
    if st.game_state != 8 or st.door_transition:
        raise RuntimeError(f"{label}: entry not settled: {st}")
    if st.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_beam")


def play_sn_east_ocean_to_electric_death(session: ControllerSession) -> SuperMetroidState:
    """East Ocean (0x94FD -> 0xCBD5): fly west through canyon, dip under c35 stalactite, enter Electric Death."""
    from super_metroid.routes.skills.race import RolloutSession

    label = "sn_east_ocean_to_ed"
    _enter_ws(session, ROOM_EAST_OCEAN, label)
    env = session.env

    def _run_fly(sess: ControllerSession, wait_f: int) -> bool:
        if wait_f:
            hold(sess, wait_f, reason=f"{label}_wait")
        hold(sess, 1, "LEFT", reason=f"{label}_turn")
        hold(sess, 4, "LEFT", "B", reason=f"{label}_runup")
        hold(sess, 18, "LEFT", "B", "A", reason=f"{label}_launch")
        try:
            fly_gates(
                sess,
                [(1500, 1175), (1200, 1205), (900, 1205), (630, 1210)],
                label=f"{label}_fly",
                fall_speed=1,
                x_tol=28,
                timeout=600,
                allowed_rooms=(ROOM_EAST_OCEAN,),
            )
            return sess.state.samus_y <= 1255 and sess.state.health > 150
        except (RuntimeError, TimeoutError):
            return False

    # Probe 0..48f dry-sill timing on a fast rollout (<0.2s) so enemy cycles NEVER knock Samus into suitless water!
    snap = env.em.get_state()
    best_wait = 0
    best_hp = -1
    try:
        for w in (0, 10, 20, 32, 46):
            env.em.set_state(snap)
            env.data.update_ram()
            rp = RolloutSession(env)
            if _run_fly(rp, w) and rp.state.health > best_hp:
                best_hp = int(rp.state.health)
                best_wait = w
                if best_hp >= int(session.state.health) - 10:
                    break
    finally:
        env.em.set_state(snap)
        env.data.update_ram()
    if not _run_fly(session, best_wait):
        raise TimeoutError(f"{label}: failed to reach x~630 dry (wait={best_wait}): {session.state}")
    # 3. Searched dip under c34..36 stalactite (y~1318), hop onto c24..28 ledge (415,1285),
    #    jump out of water onto dry c12..19 platform (250,1225), and enter Electric Death (16,1150).
    st = session.state
    door_tile = _tile_addr(70, 1, 112)
    spec = BeamSpec(
        room=ROOM_EAST_OCEAN,
        guide=(
            (st.samus_x, st.samus_y), (565, 1320), (495, 1320),
            (415, 1285), (320, 1230), (240, 1225), (110, 1160), (16, 1150),
        ),
        chords=_WEST_CHORDS,
        goal="door",
        goal_x=(-10, 32),
        goal_y=(1108, 1185),
        watch=((door_tile, 0x1000), (0x0CCE, 1)),
        reward=((door_tile, 0x1000, 8, 100.0), (door_tile, 0x1000, 0, 200.0)),
        chunk=3,
        width=300,
        per_cell=36,
        tube=128.0,
        speed_weight=8.0,
        energy_weight=2.0,
        max_frames=460,
        max_damage=120,
        smooth=False,
    )
    return play_door_leg(session, (spec,), ROOM_ELECTRIC_DEATH, label=label, settle_frames=_DOOR_SETTLE)


def play_sn_electric_death_to_spiky(session: ControllerSession) -> SuperMetroidState:
    """Electric Death (0xCBD5 -> 0xCB8B): reactive unmorph + shoot r29 c3 & r37 c12 floors -> Spiky Death."""
    from super_metroid.routes.controller_common import beam_door_exit, moonwalk_steer, read_room_tile_type

    label = "sn_ed_to_spiky"
    _enter_ws(session, ROOM_ELECTRIC_DEATH, label)
    env = session.env
    if is_morph(session.state.pose):
        unmorph(session)

    # 1. Run west to r29 c3..4 (x~60), break shot floor with DOWN+X (Wave+Plasma shoots straight through!), drop!
    for f in range(260):
        st = session.state
        if st.samus_y >= 490:
            break
        closed = read_room_tile_type(env, 29, 3) != 0
        if not closed:
            hold(session, 1, *moonwalk_steer(st, 60, tol=4, dash=True), reason=f"{label}_drop1")
        elif abs(st.samus_x - 60) > 8 and st.vertical_direction == 0:
            hold(session, 1, *moonwalk_steer(st, 60, tol=6, dash=True), reason=f"{label}_to_c3")
        elif st.vertical_direction == 0:
            hold(session, 5, "A", reason=f"{label}_hop1")
        else:
            steer = ("LEFT",) if st.samus_x > 64 else (("RIGHT",) if st.samus_x < 56 else ())
            hold(session, 1, *steer, "DOWN", *(("X",) if f % 3 == 0 else ()), reason=f"{label}_shot1")
    else:
        raise TimeoutError(f"{label}: stalled at r29 c3: {session.state}")

    # 2. Drop to r36..37 shelf, run east to r37 c12..13 (x~202), break shot floor, drop to r41!
    for f in range(280):
        st = session.state
        if st.samus_y >= 620:
            break
        closed = read_room_tile_type(env, 37, 12) != 0
        if not closed:
            hold(session, 1, *moonwalk_steer(st, 202, tol=4, dash=True), reason=f"{label}_drop2")
        elif abs(st.samus_x - 202) > 8 and st.vertical_direction == 0:
            hold(session, 1, *moonwalk_steer(st, 202, tol=6, dash=True), reason=f"{label}_to_c12")
        elif st.vertical_direction == 0:
            hold(session, 5, "A", reason=f"{label}_hop2")
        else:
            steer = ("LEFT",) if st.samus_x > 206 else (("RIGHT",) if st.samus_x < 198 else ())
            hold(session, 1, *steer, "DOWN", *(("X",) if f % 3 == 0 else ()), reason=f"{label}_shot2")
    else:
        raise TimeoutError(f"{label}: stalled at r37 c12: {session.state}")

    # 3. Sprint west and shoot r38..41 left door into Spiky Death (0xCB8B).
    return beam_door_exit(
        session, ROOM_SPIKY_DEATH, "LEFT", label=label, shoot_y=(605, 665), keep_y=640,
        settle_frames=_DOOR_SETTLE, allowed_rooms=(ROOM_ELECTRIC_DEATH, ROOM_SPIKY_DEATH),
    )


def play_sn_spiky_death_to_sponge(session: ControllerSession) -> SuperMetroidState:
    """Spiky Death (0xCB8B -> 0xCD5C): fly west over spikes into Sponge Bath."""
    label = "sn_spiky_to_sponge"
    _enter_ws(session, ROOM_SPIKY_DEATH, label)
    st = session.state
    door_tile = _tile_addr(6, 1, 32)
    spec = BeamSpec(
        room=ROOM_SPIKY_DEATH,
        guide=((st.samus_x, st.samus_y), (380, 115), (260, 115), (140, 115), (50, 130), (16, 139)),
        chords=_WEST_CHORDS,
        goal="door",
        goal_x=(-10, 32),
        goal_y=(95, 175),
        watch=((door_tile, 0x1000), (0x0CCE, 1)),
        reward=((door_tile, 0x1000, 8, 100.0), (door_tile, 0x1000, 0, 200.0)),
        chunk=3,
        width=220,
        per_cell=28,
        tube=96.0,
        speed_weight=10.0,
        energy_weight=3.0,
        max_frames=260,
        max_damage=100,
        smooth=True,
    )
    return play_door_leg(session, (spec,), ROOM_WS_SPONGE, label=label, settle_frames=_DOOR_SETTLE)


def play_sn_sponge_bath_to_ws_main(session: ControllerSession) -> SuperMetroidState:
    """Sponge Bath (0xCD5C -> 0xCAF6): sprint/fly west into Wrecked Ship Main Shaft."""
    label = "sn_sponge_to_ws_main"
    _enter_ws(session, ROOM_WS_SPONGE, label)
    st = session.state
    door_tile = _tile_addr(6, 1, 32)
    spec = BeamSpec(
        room=ROOM_WS_SPONGE,
        guide=((st.samus_x, st.samus_y), (380, 135), (260, 150), (140, 150), (50, 135), (16, 139)),
        chords=_WEST_CHORDS,
        goal="door",
        goal_x=(-10, 32),
        goal_y=(95, 175),
        watch=((door_tile, 0x1000), (0x0CCE, 1)),
        reward=((door_tile, 0x1000, 8, 100.0), (door_tile, 0x1000, 0, 200.0)),
        chunk=3,
        width=220,
        per_cell=28,
        tube=96.0,
        speed_weight=10.0,
        energy_weight=3.0,
        max_frames=240,
        max_damage=100,
        smooth=True,
    )
    return play_door_leg(session, (spec,), ROOM_WS_MAIN, label=label, settle_frames=_DOOR_SETTLE)


def _sn_ws_main_gunship_dip(session: ControllerSession, label: str) -> None:
    """Zero-RNG Gunship 100% E/R/M/S/PB dip from unpowered WS Main (0xCAF6) -> Landing Site -> back to 0xCAF6."""
    from super_metroid.routes.controller_common import beam_door_exit
    from super_metroid.routes.super_norfair_rbo.kraid_tourian import _sn_kihunter_gunship_dip

    # 1. Climb 273px up unpowered WS Main to the open blue WS Entrance door (r54 c64) -> 0xCA08.
    fly_gates(
        session,
        [(1200, 1080), (1048, 1065), (1048, 995), (1168, 955), (1168, 882), (1096, 890)],
        label=f"{label}_gd_up",
        fall_speed=1,
        x_tol=14,
        timeout=520,
        allowed_rooms=(ROOM_WS_MAIN, ROOM_WS_ENTRANCE),
    )
    beam_door_exit(
        session, ROOM_WS_ENTRANCE, "LEFT", label=f"{label}_gd_ent",
        shoot_y=(855, 925), keep_y=892, settle_frames=_DOOR_SETTLE,
        allowed_rooms=(ROOM_WS_MAIN, ROOM_WS_ENTRANCE),
    )
    # 2. Exit WS -> West Ocean (0-E spark) -> Moat -> Crateria Kihunter -> Gunship 100% refill -> back to 0x948C!
    play_sn_ws_entrance_to_west_ocean(session)
    play_sn_west_ocean_to_moat(session)
    play_sn_moat_to_kihunter(session)
    _sn_kihunter_gunship_dip(session, f"{label}_gd")

    # 3. Return east from 0x948C (west entry) -> Moat (0x95FF) -> West Ocean (0x93FE) -> WS Entrance (0xCA08) -> WS Main (0xCAF6).
    w_kh = read_wram_u16(session.env, 0x07A5)
    dcap_kh_e = 0x10002 + 2 * (6 * w_kh + (w_kh - 2))
    st = session.state
    spec_kh_e = BeamSpec(
        room=ROOM_CRATERIA_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (200, 145), (376, 160), (550, 155), (710, 139), (748, 139)),
        chords=_EAST_CHORDS,
        goal="door",
        goal_x=(725, 775),
        goal_y=(96, 172),
        watch=((dcap_kh_e, 0x1000), (0x0CCE, 1)),
        reward=((dcap_kh_e, 0x1000, 8, 80.0), (dcap_kh_e, 0x1000, 0, 160.0)),
        chunk=3,
        width=200,
        per_cell=24,
        tube=140.0,
        speed_weight=12.0,
        energy_weight=3.0,
        max_frames=360,
        max_damage=60,
        smooth=False,
    )
    play_door_leg(session, (spec_kh_e,), ROOM_MOAT, label=f"{label}_gd_kh_e", settle_frames=_DOOR_SETTLE)

    # Moat eastbound: Space Jump over center pillar (232, 82) -> West Ocean (0x93FE).
    ensure_beam_ready(session, label=f"{label}_gd_moat_b")
    fly_gates(
        session,
        [(120, 102), (232, 80), (380, 105), (445, 128)],
        label=f"{label}_gd_moat_e",
        fall_speed=1,
        x_tol=18,
        timeout=420,
        allowed_rooms=(ROOM_MOAT, ROOM_WEST_OCEAN),
    )
    beam_door_exit(
        session, ROOM_WEST_OCEAN, "RIGHT", label=f"{label}_gd_moat_door",
        shoot_y=(95, 175), keep_y=139, settle_frames=_DOOR_SETTLE,
        allowed_rooms=(ROOM_MOAT, ROOM_WEST_OCEAN),
    )

    # West Ocean eastbound: Space Jump cleanly above water surface -> drop onto east ledge -> enter WS Entrance (0xCA08).
    ensure_beam_ready(session, label=f"{label}_gd_wo_b")
    fly_gates(
        session,
        [(180, 1115), (550, 1115), (950, 1115), (1350, 1115), (1710, 1135), (1975, 1140)],
        label=f"{label}_gd_wo_e",
        fall_speed=1,
        x_tol=24,
        timeout=1400,
        allowed_rooms=(ROOM_WEST_OCEAN, ROOM_WS_ENTRANCE),
    )
    for _ in range(60):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y <= 1185:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_gd_wo_land")
    # West Ocean -> WS Entrance door (r70 c126) is Green (0xC872): open with 1 Super if still locked!
    from super_metroid.routes.controller_common import read_room_tile_type

    if any(p["bx"] == 126 and p["by"] == 70 and 0xC872 <= p["id"] <= 0xC89C for p in snapshot_plms(session.env.get_ram())):
        fast_select_weapon(session, 2, label=f"{label}_gd_wo_s_sel")
        for _ in range(3):
            st = session.state
            if st.room_id == ROOM_WS_ENTRANCE or st.door_transition or read_room_tile_type(session.env, 70, 126) == 0:
                break
            hold(session, 2, "RIGHT", "X", reason=f"{label}_gd_wo_s")
            for _ in range(16):
                st = session.state
                if st.room_id == ROOM_WS_ENTRANCE or st.door_transition or read_room_tile_type(session.env, 70, 126) == 0:
                    break
                hold(session, 1, "RIGHT", reason=f"{label}_gd_wo_sw")
        if session.state.room_id == ROOM_WEST_OCEAN and not session.state.door_transition:
            ensure_beam_ready(session, label=f"{label}_gd_wo_s_beam")
            for _ in range(45):
                st = session.state
                if st.room_id == ROOM_WS_ENTRANCE or st.door_transition or read_room_tile_type(session.env, 70, 126) == 0:
                    break
                hold(session, 1, reason=f"{label}_gd_wo_sw2")
    if session.state.room_id == ROOM_WS_ENTRANCE or session.state.door_transition:
        wait_ordinary_room(session, ROOM_WS_ENTRANCE, settle_frames=_DOOR_SETTLE, label=f"{label}_gd_wo_door")
    else:
        beam_door_exit(
            session, ROOM_WS_ENTRANCE, "RIGHT", label=f"{label}_gd_wo_door",
            shoot_y=(1120, 1185), keep_y=1160, settle_frames=_DOOR_SETTLE,
            allowed_rooms=(ROOM_WEST_OCEAN, ROOM_WS_ENTRANCE),
        )

    # WS Entrance eastbound: Speed Booster dash straight east into WS Main (0xCAF6) at (1048, 890)!
    ensure_beam_ready(session, label=f"{label}_gd_wse_b")
    for _ in range(280):
        st = session.state
        if st.room_id == ROOM_WS_MAIN or st.door_transition:
            wait_ordinary_room(session, ROOM_WS_MAIN, settle_frames=_DOOR_SETTLE, label=f"{label}_gd_wse_in")
            break
        if st.samus_x >= 910:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_gd_wse_run")
    if session.state.room_id != ROOM_WS_MAIN:
        beam_door_exit(
            session, ROOM_WS_MAIN, "RIGHT", label=f"{label}_gd_wse_door",
            shoot_y=(95, 165), keep_y=139, settle_frames=_DOOR_SETTLE,
            allowed_rooms=(ROOM_WS_ENTRANCE, ROOM_WS_MAIN),
        )
    print(
        f"[{label}] pre-Phantoon Gunship dip complete -> E={session.state.health}/{session.state.max_health} "
        f"R={session.state.reserve_health} M={session.state.missiles} S={session.state.super_missiles} "
        f"PB={session.state.power_bombs} xy=({session.state.samus_x},{session.state.samus_y})",
        flush=True,
    )


def play_sn_ws_main_to_basement(session: ControllerSession) -> SuperMetroidState:
    """WS Main Shaft (0xCAF6 -> 0xCC6F): drop from Sponge Bath door through r106..r112 shot maze to Basement."""
    from super_metroid.routes.controller_common import moonwalk_steer, read_room_tile_type

    label = "sn_ws_main_to_basement"
    _enter_ws(session, ROOM_WS_MAIN, label)
    env = session.env
    if is_morph(session.state.pose):
        unmorph(session)

    # Low-E/low-S entry guard: if E+R < 600 and S < 11 (cannot CF in WS Basement after green door),
    # dip out the open blue WS Entrance door to Landing Site Gunship for 100% E/R/M/S/PB refill!
    st_in = session.state
    if st_in.health + st_in.reserve_health < 600 and st_in.super_missiles < 11:
        if st_in.health < 200 and st_in.reserve_health >= 50:
            _sn_manual_reserve_refill(session, f"{label}_pre_gd_rsv")
        _sn_ws_main_gunship_dip(session, label)
    elif (
        st_in.health + st_in.reserve_health < 210
        and st_in.missiles >= 10
        and st_in.super_missiles >= 12
        and st_in.power_bombs >= 13
    ):
        if st_in.reserve_health > 0:
            _sn_manual_reserve_refill(session, f"{label}_pre_rsv")
        from super_metroid.routes.super_norfair_rbo.kraid_tourian import _sn_crystal_flash

        if _sn_crystal_flash(session, f"{label}_pre_cf", lay_hp=76):
            print(
                f"[{label}] low-E entry CF -> E={session.state.health}/{session.state.max_health} "
                f"R={session.state.reserve_health}/{session.state.max_reserve_health}",
                flush=True,
            )
    elif st_in.health < 180 and st_in.reserve_health >= 50:
        _sn_manual_reserve_refill(session, f"{label}_rsv")

    # 1. Zigzag down the main shaft (works from BOTH y=890 WS Entrance AND y=1163 Sponge Bath!) to r105 (y=1675).
    for _ in range(560):
        st = session.state
        if st.samus_y >= 1665 and st.vertical_direction == 0:
            break
        y = st.samus_y
        if y < 935:
            tx = 1176
        elif y < 1070:
            tx = 1048
        elif y < 1155:
            tx = 1200
        elif y < 1295:
            tx = 1056
        elif y < 1475:
            tx = 1244
        else:
            tx = 1068
        hold(session, 1, *moonwalk_steer(st, tx, tol=2 if 935 <= y < 1070 else 6, dash=True), reason=f"{label}_drop1")
    else:
        raise TimeoutError(f"{label}: stalled dropping to r105: {session.state}")

    # 2. Morph at r105 c67..68 (x~1084) and lay 1 PB right away — clears BOTH r106..108 c67..68 AND r109..112 c74..77!
    for _ in range(90):
        st = session.state
        if abs(st.samus_x - 1084) <= 8 and st.vertical_direction == 0:
            break
        hold(session, 1, *moonwalk_steer(st, 1084, tol=6, dash=True), reason=f"{label}_to_c67")
    ensure_morph(session)
    pb_done = False
    if session.state.power_bombs >= 1:
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(10):
            if int(session.state.power_bombs) < pb0:
                pb_done = True
                break
            hold(session, 2, "X", reason=f"{label}_pb")
            hold(session, 2, reason=f"{label}_pb_w")
        fast_select_weapon(session, 0, label=f"{label}_cancel_pb")
    # Drop through c67..68 into r109 passage and roll right through the cleared c74..77 chimney!
    for f in range(320):
        st = session.state
        if st.samus_y >= 1825:
            break
        if st.samus_y < 1732:
            if not pb_done and f % 40 < 2:
                hold(session, 1, "X", reason=f"{label}_bomb_c67")
            else:
                d = "RIGHT" if st.samus_x < 1080 else ("LEFT" if st.samus_x > 1088 else None)
                hold(session, 1, *((d,) if d else ()), reason=f"{label}_drop_c67")
        else:
            if st.samus_x >= 1170 and read_room_tile_type(env, 109, 75) != 0 and f % 40 < 2:
                hold(session, 1, "RIGHT", "X", reason=f"{label}_bomb_r109")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_roll_r109")
    else:
        raise TimeoutError(f"{label}: stalled crossing r106..112: {session.state}")

    # 4. Drop straight down open c69..72 gap (tx=1144) to r124 pit floor (y~1980), unmorph,
    #    fire 1 Super DOWN on r125 green hatch, fall into 0xCC6F!
    for _ in range(160):
        st = session.state
        if st.samus_y >= 1970:
            break
        tx = 1144
        d = "RIGHT" if st.samus_x < tx - 6 else ("LEFT" if st.samus_x > tx + 6 else None)
        hold(session, 1, *((d,) if d else ()), reason=f"{label}_drop2")
    unmorph(session)
    if read_room_tile_type(env, 125, 70) != 0 and session.state.super_missiles >= 1:
        fast_select_weapon(session, 2, label=f"{label}_sel_s")
    shot_cd = 0
    for f in range(260):
        st = session.state
        if st.room_id == ROOM_WS_BASEMENT or st.door_transition:
            return wait_ordinary_room(session, ROOM_WS_BASEMENT, settle_frames=_DOOR_SETTLE, label=label)
        closed = read_room_tile_type(env, 125, 70) != 0
        if not closed:
            if st.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_beam")
            else:
                hold(session, 1, *moonwalk_steer(st, 1148, tol=6, dash=False), reason=f"{label}_fall_in")
        elif abs(st.samus_x - 1148) > 10 and st.vertical_direction == 0:
            hold(session, 1, *moonwalk_steer(st, 1148, tol=6, dash=False), reason=f"{label}_cap_align")
        elif st.vertical_direction == 0:
            if shot_cd > 0:
                shot_cd -= 1
                hold(session, 1, *moonwalk_steer(st, 1148, tol=6, dash=False), reason=f"{label}_cap_wait")
            else:
                hold(session, 12, "A", reason=f"{label}_cap_hop")
                hold(session, 4, "DOWN", reason=f"{label}_cap_aim")
                hold(session, 1, "DOWN", "X", reason=f"{label}_cap_fire")
                shot_cd = 55
        else:
            if shot_cd > 0:
                shot_cd -= 1
            steer = ("LEFT",) if st.samus_x > 1154 else (("RIGHT",) if st.samus_x < 1142 else ())
            hold(session, 1, *steer, "DOWN", reason=f"{label}_cap_fall")
    raise TimeoutError(f"{label}: failed to enter WS Basement 0xCC6F: {session.state}")


def play_sn_ws_basement_to_phantoon(session: ControllerSession) -> SuperMetroidState:
    """WS Basement (0xCC6F -> 0xCD13): bomb/PB morph tunnel, 1 Super on Gadora, enter Phantoon."""
    label = "sn_ws_basement_to_phantoon"
    _enter_ws(session, ROOM_WS_BASEMENT, label)
    env = session.env

    # Low-E guard before Phantoon: WS Basement + 3-round w=60 Phantoon burns ~400-450 HP in
    # 12 E/s HELL heat. Unpowered WS Basement entry ledge is enemy-free; if E+R < 480, run a
    # Clean Crystal Flash right here to enter Phantoon at full max_health + max_reserve!
    st_in = session.state
    if (
        st_in.health + st_in.reserve_health < 480
        and st_in.missiles >= 13
        and st_in.super_missiles >= 10
        and st_in.power_bombs >= 12
    ):
        if st_in.reserve_health > 0:
            _sn_manual_reserve_refill(session, f"{label}_pre_rsv")
        from super_metroid.routes.super_norfair_rbo.kraid_tourian import _sn_crystal_flash

        if _sn_crystal_flash(session, f"{label}_pre_cf", lay_hp=76):
            print(
                f"[{label}] pre-Phantoon CF -> E={session.state.health}/{session.state.max_health} "
                f"R={session.state.reserve_health}/{session.state.max_reserve_health}",
                flush=True,
            )
    elif st_in.health < 160 and st_in.reserve_health >= 50:
        _sn_manual_reserve_refill(session, f"{label}_rsv")

    # 1. Fly straight over the inactive Work Robot (x=880, y=192) and land in front of morph tunnel (x~960).
    fly_gates(
        session,
        [(880, 118), (960, 155)],
        label=f"{label}_over_robot",
        fall_speed=1,
        x_tol=18,
        allowed_rooms=(ROOM_WS_BASEMENT,),
    )
    for _ in range(60):
        st = session.state
        if st.samus_x >= 965 and st.samus_y >= 175 and st.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_land_tunnel")

    ensure_morph(session)
    pb_used = False
    for f in range(280):
        st = session.state
        if st.samus_x >= 1152:
            break
        if st.samus_x >= 1030 and not pb_used and st.power_bombs >= 1:
            fast_select_weapon(session, 3, label=f"{label}_pb")
            pb0 = int(st.power_bombs)
            for _ in range(10):
                if int(session.state.power_bombs) < pb0:
                    pb_used = True
                    break
                hold(session, 2, "RIGHT", "X", reason=f"{label}_pb_lay")
                hold(session, 2, "RIGHT", reason=f"{label}_pb_w")
            fast_select_weapon(session, 0, label=f"{label}_pb_beam")
        elif not pb_used and st.samus_x >= 1030 and f % 38 < 2:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_bomb")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_roll")
    unmorph(session)

    # 2. Hop to Gadora eye height (y in 118..138) at x~1205, kill Gadora with 1 Super (or 3 Missiles if S==0)!
    from super_metroid.routes.controller_common import read_room_tile_type

    use_super = session.state.super_missiles >= 1
    fast_select_weapon(session, 2 if use_super else 1, label=f"{label}_gadora_wep")
    shot_cd = 0
    for f in range(420 if use_super else 960):
        st = session.state
        if st.room_id == ROOM_PHANTOON or st.door_transition:
            return wait_ordinary_room(session, ROOM_PHANTOON, settle_frames=_DOOR_SETTLE, label=label)
        gplms = [p for p in snapshot_plms(env.get_ram()) if p["id"] == _GADORA_ID]
        if not gplms:
            break
        if shot_cd > 0:
            shot_cd -= 1
        inst = gplms[0]["inst"]
        if st.samus_x < 1190:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_eye_app")
        elif st.samus_x > 1216:
            hold(session, 1, "LEFT", reason=f"{label}_eye_back")
        elif st.vertical_direction == 0 and st.samus_y > 175:
            hold(session, 8, "RIGHT", "A", reason=f"{label}_step_up")
        elif inst == _GADORA_OPEN and 116 <= st.samus_y <= 142 and shot_cd == 0:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_eye_fire")
            shot_cd = 28 if use_super else 14
        elif inst == _GADORA_OPEN and st.samus_y > 142:
            jump = st.vertical_direction == 1 or (st.vertical_direction == 0 or st.velocity_y >= 1)
            hold(session, 1, "RIGHT", *(("A",) if jump and (f % 4 < 3) else ()), reason=f"{label}_eye_hop")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_eye_wait")
    else:
        raise TimeoutError(f"{label}: Gadora did not die: {session.state}")

    # 3. Cancel to beam, open remaining blue shell (r07 c78), hop onto sill (y<=139) and enter Phantoon!
    ensure_beam_ready(session, label=f"{label}_eye_beam")
    for f in range(300):
        st = session.state
        if st.room_id == ROOM_PHANTOON or st.door_transition:
            return wait_ordinary_room(session, ROOM_PHANTOON, settle_frames=_DOOR_SETTLE, label=label)
        cap_closed = read_room_tile_type(env, 7, 78) != 0
        if cap_closed:
            if st.samus_x > 1214:
                hold(session, 1, "LEFT", reason=f"{label}_cap_back")
            elif st.samus_x < 1196:
                hold(session, 1, "RIGHT", reason=f"{label}_cap_fwd")
            elif st.vertical_direction == 0:
                hold(session, 10, "A", reason=f"{label}_cap_hop")
            else:
                hold(session, 1, "RIGHT", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_cap_open")
        else:
            if st.samus_y > 140 and st.samus_x >= 1218 and st.vertical_direction == 0:
                hold(session, 4, "LEFT", reason=f"{label}_step_back")
                hold(session, 10, "RIGHT", "B", "A", reason=f"{label}_step_hop")
                continue
            jump = (st.samus_y > 136) and (
                st.vertical_direction == 1 or (f % 4 < 2 and (st.vertical_direction == 0 or st.velocity_y >= 1))
            )
            hold(session, 1, "RIGHT", "B", *(("A",) if jump else ()), reason=f"{label}_enter_phantoon")
    raise TimeoutError(f"{label}: failed to enter Phantoon 0xCD13: {session.state}")


def _mask12_to_action(mask: int):
    import numpy as np

    return np.array([(mask >> i) & 1 for i in range(12)], dtype=np.int8)


def _sn_wait_phantoon_death(session: ControllerSession, label: str, *, max_frames: int = 1400) -> SuperMetroidState:
    """Wait out Phantoon's ~1,015f death explosion safely allowing Auto-Reserve (gs=27)."""
    from super_metroid.combat.phantoon import _death_wait_mask
    from super_metroid.ram import GameplayPhase
    from super_metroid.routes.skills.beam import _wram

    for f in range(1, max_frames + 1):
        st = session.state
        if st.phase is GameplayPhase.DEATH_OR_GAME_OVER or (st.health <= 0 and st.reserve_health == 0):
            raise RuntimeError(f"{label}: Samus died during Phantoon death anim at f={f}: {st}")
        if st.game_state != 8:
            hold(session, 1, reason=f"{label}_auto_reserve")
            continue
        if phantoon_boss_bit_set(session):
            return st
        mask = _death_wait_mask(_wram(session.env), f)
        session.step(_mask12_to_action(mask), f"{label}_death_wait")
    raise TimeoutError(f"{label}: Phantoon boss bit never set: {session.state}")


def _sn_manual_reserve_refill(
    session: ControllerSession,
    label: str,
    *,
    align_phantoon_fast: bool = False,
    phantoon_step_fn: Any = None,
) -> None:
    """Pause-menu Manual Reserve transfer (zero HELL heat drain during gs=15) + restore AUTO mode.

    When ``align_phantoon_fast=True`` inside Phantoon's room (0xCD13), probes 0..15
    paused frames (0 heat cost) before unpausing to align Round-1 RNG to fast ``w=60``
    instead of slow ``w=720`` (+132 HP and 11s saved!).
    """
    from super_metroid.ram import read_wram_u16

    env = session.env
    if session.state.reserve_health <= 0 or session.state.health >= session.state.max_health:
        return
    hold(session, 1, "START", reason=f"{label}_pause")
    for _ in range(90):
        if read_wram_u16(env, 0x0998) == 15:
            break
        hold(session, 1, "R", reason=f"{label}_pause_wait")
    for _ in range(80):
        if read_wram_u16(env, 0x0727) == 1:
            break
        hold(session, 1, "R", reason=f"{label}_equip")
    for _ in range(20):
        if (read_wram_u16(env, 0x0755) & 0xFF) == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_col0")
        hold(session, 1, reason=f"{label}_col0_w")
    for _ in range(20):
        if read_wram_u16(env, 0x09C0) == 2:
            break
        hold(session, 1, "A", reason=f"{label}_manual")
        hold(session, 2, reason=f"{label}_manual_w")
    for _ in range(10):
        if (read_wram_u16(env, 0x0756) & 0xFF) == 1:
            break
        hold(session, 1, "DOWN", reason=f"{label}_row1")
        hold(session, 1, reason=f"{label}_row1_w")
    hold(session, 1, "A", reason=f"{label}_xfer")
    for _ in range(520):
        hold(session, 1, reason=f"{label}_xfer_wait")
        if session.state.reserve_health == 0 or session.state.health >= session.state.max_health:
            break
    for _ in range(10):
        if (read_wram_u16(env, 0x0756) & 0xFF) == 0:
            break
        hold(session, 1, "UP", reason=f"{label}_row0")
        hold(session, 1, reason=f"{label}_row0_w")
    for _ in range(20):
        if read_wram_u16(env, 0x09C0) == 1:
            break
        hold(session, 1, "A", reason=f"{label}_auto")
        hold(session, 2, reason=f"{label}_auto_w")

    if align_phantoon_fast:
        from super_metroid.combat.phantoon import (
            ADDR_ENEMY0_FUNC,
            INTRO_FUNCS,
            _CANCEL,
            _LEFT,
            _RIGHT,
            _UP,
            _step_masks,
            _window,
        )
        from super_metroid.routes.skills.beam import _wram
        from super_metroid.routes.skills.race import RolloutSession

        paused_snap = env.em.get_state()
        e0 = int(session.state.health)
        best_extra = 0
        best_key = (1, 9999, 0, 9999)
        try:
            for extra in range(48):
                env.em.set_state(paused_snap)
                env.data.update_ram()
                rp = RolloutSession(env)
                if extra:
                    hold(rp, extra, reason="ew")
                for _ in range(30):
                    if read_wram_u16(env, 0x0998) != 15:
                        break
                    hold(rp, 1, "START", reason="up")
                for _ in range(120):
                    if read_wram_u16(env, 0x0998) == 8:
                        break
                    hold(rp, 1, reason="upw")
                if phantoon_step_fn is not None:
                    # Run intro + Round 1 using the EXACT same _step_phantoon(rp, rf) as live play!
                    hp0 = int(rp.state.enemy0_hp)
                    w = 9999
                    hit_f = 9999
                    for rf in range(1200):
                        if rp.state.health <= 0:
                            break
                        fn_cur = read_wram_u16(env, ADDR_ENEMY0_FUNC)
                        if w == 9999 and fn_cur not in INTRO_FUNCS:
                            w = _window(_wram(env)).wait
                            if w > 120:
                                break
                        if w < 9999 and int(rp.state.enemy0_hp) < hp0:
                            hit_f = rf
                            break
                        phantoon_step_fn(rp, rf)
                    end_e = int(rp.state.health) if rp.state.health > 0 else -999
                    key = (0 if hit_f < 9999 else 1, w if w > 60 else 60, -end_e, hit_f)
                    if key < best_key:
                        best_key, best_extra = key, extra
                    if hit_f < 9999 and w <= 60 and end_e >= e0 - 95:
                        break
                else:
                    for _ in range(900):
                        ram = _wram(env)
                        if (int(ram[ADDR_ENEMY0_FUNC]) | (int(ram[ADDR_ENEMY0_FUNC + 1]) << 8)) not in INTRO_FUNCS:
                            break
                        x = int(ram[0xAF6]) | (int(ram[0xAF7]) << 8)
                        _step_masks(env, ((_RIGHT if x < 60 else _LEFT if x > 68 else _UP) | _CANCEL,))
                    w = _window(_wram(env)).wait
                    key = (1, w, 0, extra)
                    if key < best_key:
                        best_key, best_extra = key, extra
                    if w <= 60:
                        break
        finally:
            env.em.set_state(paused_snap)
            env.data.update_ram()
        if best_extra:
            hold(session, best_extra, reason=f"{label}_rng_align")
        print(
            f"[{label}] pause reserve aligned extra={best_extra}f -> w={best_key[1]} hit={best_key[0]==0} endE={-best_key[2]}",
            flush=True,
        )

    for _ in range(30):
        if read_wram_u16(env, 0x0998) != 15:
            break
        hold(session, 1, "START", reason=f"{label}_unpause")
    for _ in range(120):
        if read_wram_u16(env, 0x0998) == 8:
            break
        hold(session, 1, reason=f"{label}_unpause_wait")


def play_sn_phantoon_fight(session: ControllerSession) -> SuperMetroidState:
    """Phantoon Boss #3 (0xCD13 -> 0xCC6F): 3-round w=60 Charged Spazer+Plasma kill + 0s death CF + exit.

    Exploits Super Norfair v1.1 Spazer+Plasma (900 dmg/charge, 0 enrage, 0 ammo)
    with pause-menu w=60 Round 1/2/3 alignment and a 0-extra-frame Crystal Flash
    inside Phantoon's 1,015f death explosion when E < 225, exiting Phantoon at
    ~830/899 HP + 200/200 R in ~4s wall clock!
    """
    from super_metroid.combat.phantoon import ADDR_ENEMY0_FUNC, INTRO_FUNCS, _window
    from super_metroid.ram import GameplayPhase, read_wram_u16
    from super_metroid.routes.skills.beam import _wram
    from super_metroid.routes.skills.race import RolloutSession

    label = "sn_phantoon_boss3"
    require_room(session, ROOM_PHANTOON, label)
    env = session.env
    use_rom = env_rom_path(env)

    if not (phantoon_boss_bit_set(session) and int(session.state.enemy0_hp) == 0):
        spin_poses = frozenset({25, 26, 27, 28, 81, 82, 129, 130})
        open_funcs = frozenset({0xD60D, 0xD65C, 0xD678, 0xD788, 0xD82A})

        def _ready_to_fire(st: SuperMetroidState) -> bool:
            if read_wram_u16(env, 0x0CD0) < 60:
                return False
            px, py = int(st.enemy0_x), int(st.enemy0_y)
            dx = px - st.samus_x
            up_dy = (st.samus_y - 18) - py
            return (
                (abs(dx) <= 24 and 18 <= up_dy <= 130)
                or (28 <= abs(dx) <= 140 and abs(up_dy) <= 18)
                or (24 <= abs(dx) <= 120 and 16 <= up_dy <= 120 and abs(abs(dx) - up_dy) <= 22)
                or (24 <= abs(dx) <= 120 and 16 <= (-up_dy) <= 120 and abs(abs(dx) - (-up_dy)) <= 22)
            )

        def _step_phantoon(sess: ControllerSession, f_idx: int, *, allow_fire: bool = True) -> None:
            st = sess.state
            fn = read_wram_u16(env, ADDR_ENEMY0_FUNC)
            if fn in INTRO_FUNCS:
                x = st.samus_x
                d = ("RIGHT",) if x < 60 else (("LEFT",) if x > 68 else ("UP",))
                hold(sess, 1, *d, "X", reason=f"{label}_intro")
                return
            chg = read_wram_u16(env, 0x0CD0)
            px, py = int(st.enemy0_x), int(st.enemy0_y)
            if fn in open_funcs:
                dx = px - st.samus_x
                up_dy = (st.samus_y - 18) - py
                in_spin = st.pose in spin_poses
                if chg >= 60 and allow_fire:
                    if abs(dx) <= 24 and 18 <= up_dy <= 130:
                        if in_spin:
                            hold(sess, 1, "UP", "X", reason=f"{label}_un_u")
                        else:
                            hold(sess, 1, "UP", reason=f"{label}_fire_u")
                        return
                    if 28 <= abs(dx) <= 140 and abs(up_dy) <= 18:
                        face_r = dx >= 0
                        if in_spin:
                            hold(sess, 1, "RIGHT" if face_r else "LEFT", "R", "X", reason=f"{label}_un_h")
                        elif (face_r and st.facing_right) or ((not face_r) and st.facing_left):
                            hold(sess, 1, reason=f"{label}_fire_h")
                        else:
                            hold(sess, 1, "RIGHT" if face_r else "LEFT", "X", reason=f"{label}_turn_h")
                        return
                    if 24 <= abs(dx) <= 120 and 16 <= up_dy <= 120 and abs(abs(dx) - up_dy) <= 22:
                        face_r = dx >= 0
                        if in_spin:
                            hold(sess, 1, "RIGHT" if face_r else "LEFT", "R", "X", reason=f"{label}_un_d")
                        elif (face_r and st.facing_right) or ((not face_r) and st.facing_left):
                            hold(sess, 1, "R", reason=f"{label}_fire_d")
                        else:
                            hold(sess, 1, "RIGHT" if face_r else "LEFT", "R", "X", reason=f"{label}_turn_d")
                        return
                    if 24 <= abs(dx) <= 120 and 16 <= (-up_dy) <= 120 and abs(abs(dx) - (-up_dy)) <= 22:
                        face_r = dx >= 0
                        if in_spin:
                            hold(sess, 1, "RIGHT" if face_r else "LEFT", "L", "X", reason=f"{label}_un_dn")
                        elif (face_r and st.facing_right) or ((not face_r) and st.facing_left):
                            hold(sess, 1, "L", reason=f"{label}_fire_dn")
                        else:
                            hold(sess, 1, "RIGHT" if face_r else "LEFT", "L", "X", reason=f"{label}_turn_dn")
                        return
                # Evade Phantoon's body collision box (suitless contact = -160 HP!) while tracking into beam range.
                if abs(dx) < 52 and abs(st.samus_y - py) < 52:
                    evade = "LEFT" if st.samus_x <= px else "RIGHT"
                    jmp = (st.vertical_direction == 0) or (st.samus_y > 140 and f_idx % 2 == 0)
                    hold(sess, 1, evade, "B", "X", *(("A",) if jmp else ()), reason=f"{label}_evade")
                    return
                tx = max(44, min(212, px if py <= 108 else (px - 56 if st.samus_x < px else px + 56)))
                steer = ("RIGHT",) if st.samus_x < tx - 4 else (("LEFT",) if st.samus_x > tx + 4 else ())
                need_up = (up_dy > 76) if py <= 108 else (up_dy > 14)
                jmp = need_up and (
                    st.vertical_direction == 1
                    or (f_idx % 2 == 0 and (st.vertical_direction == 0 or st.velocity_y >= 1))
                )
                hold(sess, 1, *steer, "B", "X", *(("A",) if jmp else ()), reason=f"{label}_track")
                return
            # Pseudo-Screw hover keeps charge=120 and dodges/destroys floor flames!
            steer = "RIGHT" if (st.samus_x < 68 or (st.samus_x < 190 and (f_idx // 50) % 2 == 0)) else "LEFT"
            need_up = st.samus_y > 86
            jmp = (
                (st.vertical_direction == 0)
                or (st.vertical_direction == 1 and st.samus_y > 68)
                or (need_up and st.velocity_y >= 1 and f_idx % 2 == 0)
            )
            hold(sess, 1, steer, "X", *(("A",) if jmp else ()), reason=f"{label}_hover")

        ensure_beam_ready(session, label=label)
        if session.state.health < min(720, session.state.max_health - 100) and session.state.reserve_health >= 50:
            _sn_manual_reserve_refill(
                session, label, align_phantoon_fast=True, phantoon_step_fn=_step_phantoon
            )
        else:
            # High-HP or zero-reserve entry: verify natural Round 1 hits fast (w<=60) AND avoids contact damage;
            # otherwise pause-align Round 1 to dodge body hits and lock w=60!
            snap0 = env.em.get_state()
            hp0 = int(session.state.enemy0_hp)
            er0 = int(session.state.health) + int(session.state.reserve_health)
            nat_w = 9999
            nat_hit = False
            nat_end_er = -999
            try:
                rp0 = RolloutSession(env)
                for rf in range(1200):
                    if rp0.state.health <= 0 and rp0.state.reserve_health == 0:
                        break
                    if rp0.state.game_state != 8:
                        hold(rp0, 1, reason="ar")
                        continue
                    fn_cur = read_wram_u16(env, ADDR_ENEMY0_FUNC)
                    if nat_w == 9999 and fn_cur not in INTRO_FUNCS:
                        nat_w = _window(_wram(env)).wait
                        if nat_w > 120:
                            break
                    if nat_w < 9999 and int(rp0.state.enemy0_hp) < hp0:
                        nat_hit = True
                        nat_end_er = int(rp0.state.health) + int(rp0.state.reserve_health)
                        break
                    _step_phantoon(rp0, rf)
            finally:
                env.em.set_state(snap0)
                env.data.update_ram()
            if not (nat_hit and nat_w <= 60 and nat_end_er >= er0 - 125):
                # Quick pause-align (transfer reserve too if it helps).
                if session.state.reserve_health >= 50 and session.state.health < session.state.max_health - 150:
                    _sn_manual_reserve_refill(
                        session, label, align_phantoon_fast=True, phantoon_step_fn=_step_phantoon
                    )
                else:
                    hold(session, 1, "START", reason=f"{label}_r1p")
                    for _ in range(90):
                        if read_wram_u16(env, 0x0998) == 15:
                            break
                        hold(session, 1, reason=f"{label}_r1pw")
                    psnap = env.em.get_state()
                    best_k = (1, 9999, 0)
                    best_ex = 0
                    try:
                        for ex in range(48):
                            env.em.set_state(psnap)
                            env.data.update_ram()
                            rp = RolloutSession(env)
                            if ex:
                                hold(rp, ex, reason="ew")
                            for _ in range(30):
                                if read_wram_u16(env, 0x0998) != 15:
                                    break
                                hold(rp, 1, "START", reason="up")
                            for _ in range(120):
                                if read_wram_u16(env, 0x0998) == 8:
                                    break
                                hold(rp, 1, reason="upw")
                            w, hf = 9999, 9999
                            for rf in range(1200):
                                if rp.state.health <= 0 and rp.state.reserve_health == 0:
                                    break
                                if rp.state.game_state != 8:
                                    hold(rp, 1, reason="ar")
                                    continue
                                fn_cur = read_wram_u16(env, ADDR_ENEMY0_FUNC)
                                if w == 9999 and fn_cur not in INTRO_FUNCS:
                                    w = _window(_wram(env)).wait
                                    if w > 120:
                                        break
                                if w < 9999 and int(rp.state.enemy0_hp) < hp0:
                                    hf = rf
                                    break
                                _step_phantoon(rp, rf)
                            end_er = (
                                int(rp.state.health) + int(rp.state.reserve_health)
                                if (rp.state.health > 0 or rp.state.reserve_health > 0)
                                else -999
                            )
                            k = (0 if hf < 9999 else 1, w if w > 60 else 60, -end_er)
                            if k < best_k:
                                best_k, best_ex = k, ex
                            if hf < 9999 and w <= 60 and end_er >= er0 - 115:
                                break
                    finally:
                        env.em.set_state(psnap)
                        env.data.update_ram()
                    if best_ex:
                        hold(session, best_ex, reason=f"{label}_r1p_ew")
                    for _ in range(30):
                        if read_wram_u16(env, 0x0998) != 15:
                            break
                        hold(session, 1, "START", reason=f"{label}_r1p_up")
                    for _ in range(120):
                        if read_wram_u16(env, 0x0998) == 8:
                            break
                        hold(session, 1, reason=f"{label}_r1p_upw")

        def _align_shot_delay_w60(start_hp: int, cur_rf: int) -> tuple[int, bool]:
            """Zero-pause in-game alignment: delay charge release by 0..12f so NEXT round rolls w=60 cleanly."""
            snap = env.em.get_state()
            e0 = int(session.state.health) + int(session.state.reserve_health)
            best_key = (1, 1, 9999, 0, 9999)
            best_d = 0
            best_ok = False
            try:
                for d in range(13):
                    env.em.set_state(snap)
                    env.data.update_ram()
                    rp = RolloutSession(env)
                    hit1 = False
                    next_w = 9999
                    hit2 = 9999
                    for k in range(740):
                        if rp.state.health <= 0 and rp.state.reserve_health == 0:
                            break
                        if rp.state.game_state != 8:
                            hold(rp, 1, reason="ar")
                            continue
                        cur_hp = int(rp.state.enemy0_hp)
                        if not hit1 and cur_hp < start_hp:
                            hit1 = True
                        if hit1 and next_w == 9999 and read_wram_u16(env, ADDR_ENEMY0_FUNC) == 0xD5E7:
                            next_w = _window(_wram(env)).wait
                            if next_w > 120:
                                break
                        if hit1 and next_w <= 120 and cur_hp < start_hp - 900:
                            hit2 = k
                            break
                        _step_phantoon(rp, cur_rf + k, allow_fire=(k >= d))
                    end_er = (
                        int(rp.state.health) + int(rp.state.reserve_health)
                        if (rp.state.health > 0 or rp.state.reserve_health > 0)
                        else -999
                    )
                    clean_ok = hit1 and next_w <= 60 and hit2 < 9999 and end_er >= max(110, e0 - 155)
                    key = (
                        0 if hit1 else 1,
                        0 if clean_ok else 1,
                        next_w if next_w > 60 else 60,
                        -end_er,
                        d,
                    )
                    if key < best_key:
                        best_key, best_d = key, d
                        best_ok = clean_ok
                    if clean_ok and end_er >= e0 - 120:
                        break
            finally:
                env.em.set_state(snap)
                env.data.update_ram()
            # If no zero-pause delay kept HP safe with w=60, fire immediately (d=0) and let pause-align handle R+1!
            if not best_ok:
                best_d = 0
            print(
                f"[{label}] shot-delay align hp={start_hp}: d={best_d}f w={best_key[2]} clean={best_ok} ER={-best_key[3]}",
                flush=True,
            )
            return best_d, best_ok

        def _align_next_round_w60(start_hp: int) -> None:
            hold(session, 1, "START", reason=f"{label}_pa")
            for _ in range(90):
                if read_wram_u16(env, 0x0998) == 15:
                    break
                hold(session, 1, reason=f"{label}_paw")
            snap = env.em.get_state()
            e0 = int(session.state.health) + int(session.state.reserve_health)
            best_key = (1, 9999, 0, 9999)
            best_extra = 0
            try:
                for extra in range(96):
                    if extra >= 48 and best_key[0] == 0 and best_key[1] <= 60 and (-best_key[2]) >= e0 - 150:
                        break
                    env.em.set_state(snap)
                    env.data.update_ram()
                    rp = RolloutSession(env)
                    if extra:
                        hold(rp, extra, reason="ew")
                    for _ in range(30):
                        if read_wram_u16(env, 0x0998) != 15:
                            break
                        hold(rp, 1, "START", reason="up")
                    for _ in range(120):
                        if read_wram_u16(env, 0x0998) == 8:
                            break
                        hold(rp, 1, "X", reason="upw")
                    w = 9999
                    hit_f = 9999
                    for rf in range(720):
                        if rp.state.health <= 0 and rp.state.reserve_health == 0:
                            break
                        if rp.state.game_state != 8:
                            hold(rp, 1, reason="ar")
                            continue
                        if int(rp.state.enemy0_hp) < start_hp:
                            hit_f = rf
                            break
                        if w == 9999 and read_wram_u16(env, ADDR_ENEMY0_FUNC) == 0xD5E7:
                            w = _window(_wram(env)).wait
                            if w > 120:
                                break
                        _step_phantoon(rp, rf)
                    end_e = (int(rp.state.health) + int(rp.state.reserve_health)) if (rp.state.health > 0 or rp.state.reserve_health > 0) else -999
                    key = (0 if hit_f < 9999 else 1, w if w > 60 else 60, -end_e, hit_f)
                    if key < best_key:
                        best_key, best_extra = key, extra
                    if hit_f < 9999 and w <= 60 and end_e >= e0 - 115:
                        break
            finally:
                env.em.set_state(snap)
                env.data.update_ram()
            if best_extra:
                hold(session, best_extra, reason=f"{label}_pa_ew")
            for _ in range(30):
                if read_wram_u16(env, 0x0998) != 15:
                    break
                hold(session, 1, "START", reason=f"{label}_pa_up")
            for _ in range(120):
                if read_wram_u16(env, 0x0998) == 8:
                    break
                hold(session, 1, "X", reason=f"{label}_pa_upw")
            print(
                f"[{label}] round pause-aligned extra={best_extra}f -> w={best_key[1]} hit={best_key[0]==0} endER={-best_key[2]}",
                flush=True,
            )

        shot_planned_hp: set[int] = set()
        aligned_hp: set[int] = set()
        round_f = 0
        for f in range(3600):
            st = session.state
            if st.phase is GameplayPhase.DEATH_OR_GAME_OVER or (st.health <= 0 and st.reserve_health == 0):
                raise RuntimeError(f"{label}: Samus died fighting Phantoon: {st}")
            if st.game_state != 8:
                hold(session, 1, reason=f"{label}_auto_reserve")
                continue
            hp = int(st.enemy0_hp)
            fn = read_wram_u16(env, ADDR_ENEMY0_FUNC)
            if hp == 0 and fn not in INTRO_FUNCS:
                print(
                    f"[{label}] Phantoon defeated f={f} E={st.health}/{st.max_health} "
                    f"R={st.reserve_health} M={st.missiles} S={st.super_missiles} PB={st.power_bombs}",
                    flush=True,
                )
                break
            if fn in open_funcs and hp > 900 and hp not in shot_planned_hp and _ready_to_fire(st):
                shot_planned_hp.add(hp)
                d_wait, ok_w60 = _align_shot_delay_w60(hp, round_f)
                if ok_w60:
                    aligned_hp.add(hp - 900)
                for _ in range(d_wait):
                    _step_phantoon(session, round_f, allow_fire=False)
                    round_f += 1
                _step_phantoon(session, round_f, allow_fire=True)
                round_f += 1
                continue
            if fn == 0xD6D4 and hp > 0 and hp not in aligned_hp:
                aligned_hp.add(hp)
                _align_next_round_w60(hp)
                round_f = 0
                continue
            _step_phantoon(session, round_f)
            round_f += 1
        else:
            raise TimeoutError(f"{label}: Phantoon still alive HP={session.state.enemy0_hp}: {session.state}")

        # Wait 45f hovering safely while lingering Phantoon flames clear, then if E+R < 900
        # (since mandatory 1,015f death explosion drains ~210-250 HP in 12 E/s heat, leaving
        # < 650 HP for the ~607 HP exit to Sloaters), run a 0-extra-frame Crystal Flash!
        for df in range(45):
            st = session.state
            if st.health <= 52 and st.reserve_health == 0:
                break
            jmp = (st.vertical_direction == 1 and st.samus_y > 75) or (st.samus_y > 95 and st.velocity_y >= 1 and df % 2 == 0)
            hold(session, 1, "LEFT" if st.samus_x > 64 else "RIGHT", *(("A",) if jmp else ()), reason=f"{label}_clear_flames")
        if (
            session.state.health + session.state.reserve_health < 900
            and session.state.health + session.state.reserve_health >= 36
            and session.state.missiles >= 10
            and session.state.super_missiles >= 10
            and session.state.power_bombs >= 11
        ):
            if session.state.reserve_health > 0:
                _sn_manual_reserve_refill(session, label)
            from super_metroid.routes.super_norfair_rbo.kraid_tourian import _sn_crystal_flash

            if _sn_crystal_flash(session, f"{label}_death_cf", lay_hp=76):
                print(
                    f"[{label}] death-anim Crystal Flash -> E={session.state.health}/{session.state.max_health} "
                    f"R={session.state.reserve_health}/{session.state.max_reserve_health}",
                    flush=True,
                )
        _sn_wait_phantoon_death(session, label)

    st_pre_exit = session.state
    if st_pre_exit.health + st_pre_exit.reserve_health < 640:
        from super_metroid.routes.skills.beam import sweep_drops

        sweep_drops(session, label=f"{label}_drops", exit_x=40)
        st_pre_exit = session.state
    want_e = max(80, min(int(st_pre_exit.max_health), 720 - int(st_pre_exit.reserve_health)))
    st = play_phantoon_fast_exit(
        session, min_energy=want_e, min_supers=6, min_pbs=6, rom_path=use_rom
    )
    if st is None:
        st = play_phantoon_loot_exit(session, collect=True)
    if not phantoon_boss_bit_set(session):
        raise RuntimeError(f"{label}: Phantoon boss bit not set on exit: {st}")
    return st


def play_sn_ws_basement_to_main(session: ControllerSession) -> SuperMetroidState:
    """WS Basement return (0xCC6F -> 0xCAF6): powered morph roll west + Space Jump up ceiling hatch."""
    label = "sn_ws_basement_to_main"
    _enter_ws(session, ROOM_WS_BASEMENT, label)
    env = session.env
    if session.state.health < 250 and session.state.reserve_health >= 50:
        _sn_manual_reserve_refill(session, f"{label}_rsv")

    # 1. Drop off the Phantoon-door ledge onto the morph-tunnel floor and roll west past x <= 900.
    for _ in range(120):
        st = session.state
        if st.samus_x <= 1160 and st.samus_y >= 175 and st.velocity_y == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_to_tunnel")
    ensure_morph(session)
    pb_used = False
    prev_x = int(session.state.samus_x)
    stall = 0
    for f in range(360):
        st = session.state
        if st.samus_x <= 900:
            break
        if not is_morph(st.pose):
            ensure_morph(session)
        cur_x = int(st.samus_x)
        stall = stall + 1 if abs(cur_x - prev_x) < 2 else 0
        prev_x = cur_x
        if stall >= 6 and not pb_used and st.power_bombs >= 1:
            # 1 PB clears the entire bomb-block tunnel and nearby Atomics in one blast!
            fast_select_weapon(session, 3, label=f"{label}_pb")
            pb0 = int(session.state.power_bombs)
            for _ in range(10):
                if int(session.state.power_bombs) < pb0:
                    pb_used = True
                    break
                hold(session, 2, "LEFT", "X", reason=f"{label}_pb_lay")
                hold(session, 2, "LEFT", reason=f"{label}_pb_w")
            fast_select_weapon(session, 0, label=f"{label}_pb_beam")
            stall = 0
        elif stall >= 14 and f % 65 < 2:
            hold(session, 2, "LEFT", "X", reason=f"{label}_bomb")
            stall = 0
        else:
            hold(session, 1, "LEFT", reason=f"{label}_roll_west")
    if session.state.samus_x > 900:
        raise TimeoutError(f"{label}: stuck in morph tunnel: {session.state}")
    unmorph(session)
    ensure_beam_ready(session, label=f"{label}_beam")

    # 2. Solid platform is r08 c36..44 (x=576..719, y=128..143) with top at y=112 (samus_y=91).
    # Blue ceiling hatch is r02 c38..41 (x=608..671, center x=640, y=32..47).
    # Space Jump UP east of platform at x=760 to y=82, then glide left over platform to (640, 82)!
    fly_gates(
        session,
        [(760, 82), (640, 82)],
        label=f"{label}_to_hatch",
        fall_speed=1,
        x_tol=16,
        timeout=450,
        allowed_rooms=(ROOM_WS_BASEMENT, ROOM_WS_MAIN),
    )
    for f in range(300):
        st = session.state
        if st.room_id == ROOM_WS_MAIN or st.door_transition:
            return wait_ordinary_room(session, ROOM_WS_MAIN, settle_frames=_DOOR_SETTLE, label=label)
        if is_morph(st.pose):
            unmorph(session)
            continue
        dx = 640 - st.samus_x
        if st.samus_y > 115:
            # Dropped off platform: Space Jump back around east lip x=760 -> (640, 82).
            fly_gates(
                session,
                [(760, 82), (640, 82)],
                label=f"{label}_remount",
                fall_speed=1,
                x_tol=16,
                timeout=400,
                allowed_rooms=(ROOM_WS_BASEMENT, ROOM_WS_MAIN),
            )
            continue
        if abs(dx) > 10:
            d = "RIGHT" if dx > 0 else "LEFT"
            jump = (st.vertical_direction == 1) or (
                f % 2 == 0 and (st.vertical_direction == 0 or st.velocity_y >= 1)
            )
            hold(session, 1, d, *(("A",) if jump else ()), reason=f"{label}_align_hatch")
        elif f < 24 or (f % 60 < 16 and st.samus_y >= 80):
            # Fire UP shots at blue hatch r02 c38..41 (y=32..47) from platform (samus_y<=95).
            hold(session, 1, "UP", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_shoot_hatch")
        else:
            jump = (st.vertical_direction == 1) or (
                f % 2 == 0 and (st.vertical_direction == 0 or st.velocity_y >= 1)
            )
            hold(
                session,
                1,
                "UP",
                *(("A",) if jump else ()),
                *(("X",) if f % 10 == 0 else ()),
                reason=f"{label}_up_hatch",
            )
    raise TimeoutError(f"{label}: failed to enter WS Main 0xCAF6: {session.state}")


def play_sn_ws_main_to_entrance(session: ControllerSession) -> SuperMetroidState:
    """WS Main Shaft exit (0xCAF6 -> 0xCA08): climb from Basement hatch through r109 morph tunnel -> WS Entrance."""
    from super_metroid.routes.controller_common import beam_door_exit, read_room_tile_type

    label = "sn_ws_main_to_entrance"
    _enter_ws(session, ROOM_WS_MAIN, label)
    env = session.env
    if session.state.health < 320 and session.state.reserve_health >= 50:
        _sn_manual_reserve_refill(session, f"{label}_rsv")
    if is_morph(session.state.pose):
        unmorph(session)

    # 1. Space Jump straight up the open c71..72 gap (x=1152) clearing r119/r120, then east under c76..77 chimney.
    fly_gates(
        session,
        [(1152, 1875), (1228, 1845)],
        label=f"{label}_to_chimney",
        fall_speed=1,
        x_tol=16,
        timeout=360,
        allowed_rooms=(ROOM_WS_MAIN,),
    )

    # 2. Break r112..r109 c74..77 shot blocks with UP+X Wave+Spazer+Plasma, Space Jump onto r112 c74 (1192, 1771),
    # then Morph Ball + 1 Bomb Jump straight up onto r110 c73 (y~1755) into the r109 morph tunnel!
    for f in range(120):
        st = session.state
        if (
            read_room_tile_type(env, 112, 75) == 0
            and read_room_tile_type(env, 111, 76) == 0
            and read_room_tile_type(env, 110, 74) == 0
            and read_room_tile_type(env, 109, 74) == 0
        ):
            break
        dx = 1226 - st.samus_x
        steer = ("RIGHT",) if dx > 6 else (("LEFT",) if dx < -6 else ())
        jump = (st.vertical_direction == 0 or st.velocity_y >= 2) and (f % 6 < 2)
        hold(
            session,
            1,
            *steer,
            "UP",
            *(("A",) if jump else ()),
            *(("X",) if f % 4 == 0 else ()),
            reason=f"{label}_shoot_chimney",
        )

    fly_gates(
        session,
        [(1226, 1768), (1192, 1768)],
        label=f"{label}_onto_r112",
        fall_speed=1,
        x_tol=10,
        timeout=240,
        allowed_rooms=(ROOM_WS_MAIN,),
    )
    # Land cleanly on r112 c74 (y=1771 standing -> y=1785 morphed) before morphing.
    for _ in range(30):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_bj_land")
    ensure_beam_ready(session, label=f"{label}_bj_beam")
    ensure_morph(session)
    for attempt in range(5):
        st = session.state
        if st.samus_x <= 1175 and st.samus_y <= 1762:
            break
        if st.samus_y > 1796:
            unmorph(session)
            fly_gates(
                session,
                [(1226, 1768), (1192, 1768)],
                label=f"{label}_reclimb_{attempt}",
                fall_speed=1,
                x_tol=10,
                timeout=200,
                allowed_rooms=(ROOM_WS_MAIN,),
            )
            for _ in range(30):
                if session.state.vertical_direction == 0:
                    break
                hold(session, 1, reason=f"{label}_reland")
            ensure_morph(session)
        # Center Morph Ball on r112 c74 (x=1188..1193, y=1785), right against the r110 c73 step.
        for _ in range(20):
            st = session.state
            if st.samus_x <= 1175 and st.samus_y <= 1762:
                break
            if st.samus_x > 1193:
                hold(session, 1, "LEFT", reason=f"{label}_bj_l")
            elif st.samus_x < 1188:
                hold(session, 1, "RIGHT", reason=f"{label}_bj_r")
            elif st.vertical_direction == 0:
                break
            else:
                hold(session, 1, reason=f"{label}_bj_settle")
        if session.state.samus_x <= 1175 and session.state.samus_y <= 1762:
            break
        # Lay 1 Morph Bomb, wait 52f idle for fuse, then hold LEFT for ~58f to pop onto r110 c73 (y=1753)!
        hold(session, 2, "X", reason=f"{label}_bj_bomb")
        for bf in range(110):
            st = session.state
            if st.samus_x <= 1175 and st.samus_y <= 1762:
                break
            hold(session, 1, *(() if bf < 52 else ("LEFT",)), reason=f"{label}_bj_tuck")
    if session.state.samus_x > 1175 or session.state.samus_y > 1762:
        raise TimeoutError(f"{label}: failed r109 bomb-jump tuck: {session.state}")

    # 3. Roll west through r109 to c68 (x~1094), lay a regular bomb to break r109 c68 + r108 c67..68,
    # unmorph at c68, shoot UP+X to break r106..107 c67..68, then Space Jump up to r105 (y<=1668)!
    ensure_morph(session)
    prev_x = int(session.state.samus_x)
    stall = 0
    for f in range(360):
        st = session.state
        if st.samus_x <= 1094 and read_room_tile_type(env, 108, 67) == 0:
            break
        cur_x = int(st.samus_x)
        stall = stall + 1 if abs(cur_x - prev_x) < 2 else 0
        prev_x = cur_x
        if (stall >= 6 or st.samus_x <= 1112) and f % 68 < 2:
            hold(session, 2, "LEFT", "X", reason=f"{label}_bomb_c68")
            stall = 0
        else:
            d = "LEFT" if st.samus_x > 1090 else ("RIGHT" if st.samus_x < 1084 else None)
            hold(session, 1, *((d,) if d else ()), reason=f"{label}_roll_west")
    unmorph(session)
    for f in range(120):
        st = session.state
        if read_room_tile_type(env, 106, 67) == 0 and read_room_tile_type(env, 107, 67) == 0:
            break
        dx = 1088 - st.samus_x
        steer = ("RIGHT",) if dx > 6 else (("LEFT",) if dx < -6 else ())
        hold(session, 1, *steer, "UP", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_shoot_c67")

    # 4. Fast 3-leg searched climb out of c67..68 straight up to r54 c64 (0xCA08) — saves ~550f & ~150 HP!
    from super_metroid.routes.skills.beam import play_climb

    if session.state.health < 220 and session.state.reserve_health >= 50:
        _sn_manual_reserve_refill(session, f"{label}_climb_rsv")

    fly_gates(
        session,
        [(1088, 1658)],
        label=f"{label}_out_c67",
        fall_speed=1,
        x_tol=12,
        timeout=180,
        allowed_rooms=(ROOM_WS_MAIN,),
    )
    climb_chords = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B")
    door_chords = climb_chords + ("L+X", "L+A+X", "L+B+X", "L+A+B+X", "X")
    try:
        st = session.state
        leg1 = BeamSpec(
            room=ROOM_WS_MAIN,
            guide=((st.samus_x, st.samus_y), (1072, 1580), (1224, 1500), (1224, 1380), (1056, 1295), (1056, 1220)),
            chords=climb_chords,
            goal="region",
            goal_x=(1035, 1110),
            goal_y=(1180, 1245),
            chunk=3,
            width=180,
            per_cell=24,
            tube=110.0,
            speed_weight=6.0,
            energy_weight=2.0,
            max_frames=280,
            max_damage=100,
            max_drop=80,
            miss_cost=16.0,
            footing_quota=0.25,
            smooth=False,
        )
        play_climb(session, (leg1,), label=f"{label}_c1")
        st = session.state
        leg2 = BeamSpec(
            room=ROOM_WS_MAIN,
            guide=(
                (st.samus_x, st.samus_y), (1200, 1170), (1200, 1080),
                (1048, 1055), (1048, 975), (1168, 955), (1168, 880),
            ),
            chords=climb_chords,
            goal="region",
            goal_x=(1130, 1210),
            goal_y=(855, 905),
            chunk=3,
            width=220,
            per_cell=26,
            tube=96.0,
            speed_weight=6.0,
            energy_weight=2.0,
            max_frames=280,
            max_damage=100,
            max_drop=80,
            miss_cost=16.0,
            footing_quota=0.25,
            smooth=False,
        )
        play_climb(session, (leg2,), label=f"{label}_c2")
        st = session.state
        door_tile = _tile_addr(54, 65, 80)
        leg3 = BeamSpec(
            room=ROOM_WS_MAIN,
            guide=((st.samus_x, st.samus_y), (1096, 890), (1040, 890)),
            chords=door_chords,
            goal="door",
            goal_x=(1020, 1060),
            goal_y=(850, 925),
            watch=((door_tile, 0x1000), (0x0CCE, 1)),
            reward=((door_tile, 0x1000, 8, 100.0), (door_tile, 0x1000, 0, 200.0)),
            chunk=3,
            width=160,
            per_cell=24,
            tube=96.0,
            speed_weight=8.0,
            energy_weight=2.0,
            max_frames=160,
            max_damage=60,
            smooth=False,
        )
        return play_door_leg(session, (leg3,), ROOM_WS_ENTRANCE, label=f"{label}_c3", settle_frames=_DOOR_SETTLE)
    except TimeoutError:
        fly_gates(
            session,
            [
                (1072, 1580), (1224, 1500), (1224, 1380), (1056, 1295), (1056, 1220),
                (1200, 1170), (1200, 1080), (1048, 1065), (1048, 1000),
                (1168, 955), (1168, 882), (1096, 890),
            ],
            label=f"{label}_climb_fb",
            fall_speed=1,
            x_tol=10,
            timeout=1400,
            allowed_rooms=(ROOM_WS_MAIN, ROOM_WS_ENTRANCE),
        )
        return beam_door_exit(
            session, ROOM_WS_ENTRANCE, "LEFT", label=label, shoot_y=(855, 925), keep_y=892,
            settle_frames=_DOOR_SETTLE, allowed_rooms=(ROOM_WS_MAIN, ROOM_WS_ENTRANCE),
        )


def play_sn_ws_entrance_to_west_ocean(session: ControllerSession) -> SuperMetroidState:
    """WS Entrance (0xCA08 -> 0x93FE): Speed-Booster dash west, store 0-E shinespark at door, enter West Ocean."""
    label = "sn_ws_entrance_to_ocean"
    _enter_ws(session, ROOM_WS_ENTRANCE, label)
    if session.state.health < 120 and session.state.reserve_health >= 50:
        _sn_manual_reserve_refill(session, f"{label}_rsv")
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)

    # Arm-pumped blue dash west across WS Entrance, store shinespark right before West Ocean door
    # so play_sn_west_ocean_to_moat can horizontal-shinespark 2,000px across West Ocean in ~440f!
    spark_stored = False
    for f in range(320):
        st = session.state
        if st.room_id == ROOM_WEST_OCEAN or st.door_transition:
            return wait_ordinary_room(session, ROOM_WEST_OCEAN, settle_frames=_DOOR_SETTLE, label=label)
        if not spark_stored and st.speed_counter >= 4 and st.samus_x <= 155 and st.vertical_direction == 0:
            hold(session, 1, "LEFT", "B", "DOWN", reason=f"{label}_store_spark")
            if session.state.shinespark_timer > 0:
                spark_stored = True
            continue
        if spark_stored:
            hold(session, 1, "LEFT", "B", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_enter_spark")
        else:
            pump = (f % 2 == 0) and st.samus_x > 165
            shoot = (f % 6 == 0) and st.samus_x <= 320
            hold(session, 1, "LEFT", "B", *(("X",) if shoot else ("L",) if pump else ()), reason=f"{label}_dash")

    st = session.state
    door_tile = _tile_addr(6, 1, 64)
    spec = BeamSpec(
        room=ROOM_WS_ENTRANCE,
        guide=((st.samus_x, st.samus_y), (850, 145), (600, 145), (350, 145), (120, 139), (16, 139)),
        chords=_WEST_CHORDS,
        goal="door",
        goal_x=(-10, 32),
        goal_y=(95, 175),
        watch=((door_tile, 0x1000), (0x0CCE, 1)),
        reward=((door_tile, 0x1000, 8, 100.0), (door_tile, 0x1000, 0, 200.0)),
        chunk=3,
        width=220,
        per_cell=28,
        tube=100.0,
        speed_weight=12.0,
        energy_weight=2.0,
        max_frames=320,
        max_damage=100,
        smooth=False,
    )
    return play_door_leg(session, (spec,), ROOM_WEST_OCEAN, label=label, settle_frames=_DOOR_SETTLE)


def play_sn_west_ocean_to_moat(session: ControllerSession) -> SuperMetroidState:
    """West Ocean (0x93FE -> 0x95FF): 0-energy horizontal Shinespark west straight to Moat (~440f!), SJ fallback."""
    from super_metroid.routes.controller_common import CROUCH_POSES

    label = "sn_west_ocean_to_moat"
    _enter_ws(session, ROOM_WEST_OCEAN, label)
    if session.state.health < 100 and session.state.reserve_health >= 50:
        _sn_manual_reserve_refill(session, f"{label}_rsv")
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)

    # Fast path: if WS Entrance delivered a stored shinespark, launch a 0-energy horizontal LEFT
    # shinespark straight along the unobstructed y=1120..1183 air corridor to the Moat door!
    if session.state.shinespark_timer >= 35:
        for _ in range(35):
            st = session.state
            if st.vertical_direction == 0 and st.pose in (1, 2) and st.velocity_x == 0 and st.momentum_x == 0:
                break
            if st.pose in CROUCH_POSES:
                hold(session, 1, "UP", reason=f"{label}_spark_stand")
            else:
                hold(session, 1, reason=f"{label}_spark_stop")
        if session.state.shinespark_timer >= 15:
            hold(session, 20, "LEFT", "A", reason=f"{label}_spark_launch")
            for f in range(360):
                st = session.state
                if st.room_id == ROOM_MOAT or st.door_transition:
                    return wait_ordinary_room(session, ROOM_MOAT, settle_frames=_DOOR_SETTLE, label=label)
                if st.pose in range(199, 207):
                    hold(session, 1, "LEFT", reason=f"{label}_spark_fly")
                elif st.samus_x <= 240:
                    hold(session, 1, "LEFT", "B", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_spark_door")
                else:
                    break

    # Fallback path (no stored shinespark): Space Jump cleanly west above the water surface.
    for _ in range(45):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_entry_land")
    if session.state.pose in CROUCH_POSES:
        hold(session, 4, "UP", reason=f"{label}_uncrouch")
    for _ in range(90):
        st = session.state
        if st.samus_x <= 1760:
            break
        if st.pose in CROUCH_POSES:
            hold(session, 2, "UP", reason=f"{label}_uncrouch_run")
            continue
        hold(session, 1, "LEFT", "B", reason=f"{label}_exit_overhang")
    fly_gates(
        session,
        [(1650, 1115), (1350, 1105), (950, 1105), (550, 1105), (180, 1125), (65, 1145)],
        label=f"{label}_fly",
        fall_speed=1,
        x_tol=24,
        timeout=900,
        allowed_rooms=(ROOM_WEST_OCEAN, ROOM_MOAT),
    )
    st = session.state
    if st.room_id == ROOM_MOAT:
        return wait_ordinary_room(session, ROOM_MOAT, settle_frames=_DOOR_SETTLE, label=label)
    door_tile = _tile_addr(70, 1, 128)
    spec = BeamSpec(
        room=ROOM_WEST_OCEAN,
        guide=((st.samus_x, st.samus_y), (40, 1140), (14, 1140)),
        chords=_WEST_CHORDS,
        goal="door",
        goal_x=(-10, 32),
        goal_y=(1095, 1185),
        watch=((door_tile, 0x1000), (0x0CCE, 1)),
        reward=((door_tile, 0x1000, 8, 100.0), (door_tile, 0x1000, 0, 200.0)),
        chunk=3,
        width=180,
        per_cell=26,
        tube=96.0,
        max_frames=180,
        max_damage=40,
        energy_weight=2.0,
        smooth=False,
    )
    return play_door_leg(session, (spec,), ROOM_MOAT, label=label, settle_frames=_DOOR_SETTLE)


def play_sn_moat_to_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Moat (0x95FF -> 0x948C): Space Jump west over center pillar straight to Crateria Kihunter."""
    label = "sn_moat_to_kihunter"
    _enter_ws(session, ROOM_MOAT, label)
    st = session.state
    door_tile = _tile_addr(6, 1, 32)
    spec = BeamSpec(
        room=ROOM_MOAT,
        guide=((st.samus_x, st.samus_y), (360, 100), (232, 86), (110, 110), (45, 139), (16, 139)),
        chords=_WEST_CHORDS,
        goal="door",
        goal_x=(-10, 32),
        goal_y=(95, 175),
        watch=((door_tile, 0x1000), (0x0CCE, 1)),
        reward=((door_tile, 0x1000, 8, 100.0), (door_tile, 0x1000, 0, 200.0)),
        chunk=3,
        width=240,
        per_cell=30,
        tube=96.0,
        speed_weight=12.0,
        energy_weight=2.0,
        max_frames=260,
        max_damage=40,
        smooth=False,
    )
    return play_door_leg(session, (spec,), ROOM_CRATERIA_KIHUNTER, label=label, settle_frames=_DOOR_SETTLE)


__all__ = [
    "ROOM_EAST_OCEAN",
    "ROOM_ELECTRIC_DEATH",
    "ROOM_SPIKY_DEATH",
    "ROOM_WS_ETANK",
    "play_sn_east_ocean_to_electric_death",
    "play_sn_electric_death_to_spiky",
    "play_sn_moat_to_kihunter",
    "play_sn_phantoon_fight",
    "play_sn_spiky_death_to_sponge",
    "play_sn_sponge_bath_to_ws_main",
    "play_sn_west_ocean_to_moat",
    "play_sn_ws_basement_to_main",
    "play_sn_ws_basement_to_phantoon",
    "play_sn_ws_entrance_to_west_ocean",
    "play_sn_ws_main_to_basement",
    "play_sn_ws_main_to_entrance",
]
