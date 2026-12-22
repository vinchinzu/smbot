"""Pure Ice Beam Gate Room → Ice Beam Acid Room (left blue door).

Tape: ``speed_to_wave_ice_moat_human.json`` f10817→11231 entry Acid ~(786,651).
Human path: floor run LEFT along y≈651 from Business entry ~(1752,651), mid
crouch/hop around x≈880–900, enter left door. Skips Ice Tutorial on entry.

**Loadout:** needs **Speed** (Boost Blocks / solid around x≈1045 without it)
and preferably Wave (product continuous tip). Pure sources from pre-Speed
Business continuous will stick mid-room — use Wave tip handoff / grant Speed
for pure probes until continuous Wave→Business exists.
"""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    hold,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.skills.geometry import STANDING_POSES
from super_metroid.routes.rooms.rooms import ROOM_ICE_ACID, ROOM_ICE_GATE
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam
from super_metroid.routes.skills.knockback import (
    escape_knockback_spin,
    is_knockback,
)

# Floor band after Business Super entry (human ordinary ~(1752, 651)).
_GATE_FLOOR_Y = (600, 720)
# Mid crouch/hop (human pose 42 sink then A around x 885–920).
_MID_HOP_X = (820, 940)
# Left blue door to Acid (place-green ~780; tape entry 786).
_LEFT_DOOR_X = 50
_RUN_FRAMES = 1200
_ACID_SETTLE = 280
# collected_items bit for Speed Booster.
_SPEED_MASK = 0x2000


def play_ice_gate_to_acid(session: ControllerSession) -> SuperMetroidState:
    """Ice Gate right-lip entry → ordinary Acid Room via left blue door.

    Source: pure Business→Gate handoff with **Speed** loadout (Wave tip
    handoff preferred). Exit: Acid ``0xA75D`` ordinary.
    """
    label = "ice_gate_to_acid"
    require_room(session, ROOM_ICE_GATE, label)

    items = int(getattr(session.state, "collected_items", 0) or 0)
    if items & _SPEED_MASK == 0:
        # Soft warning path: still try (may clear if blocks already open).
        # Product pure expects Speed from Wave continuous spine.
        pass

    unmorph(session)
    if int(session.state.selected_item) != 0:
        select_weapon(session, 0)

    mid_hop_done = False
    for frame in range(_RUN_FRAMES):
        state = session.state
        if state.room_id == ROOM_ICE_ACID:
            break

        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="LEFT",
                run_frames=3,
                spin_frames=14,
                label=f"{label}_kb",
                run_with=("B", "X"),
                spin_with=("B", "A"),
                ensure_beam=True,
                break_on_motion_clear=True,
            )
            continue

        x = int(state.samus_x)
        y = int(state.samus_y)
        pose = int(state.pose)
        grounded = int(state.velocity_y) == 0 and pose in STANDING_POSES | frozenset(
            {37, 38, 9, 10, 1, 2}
        )

        # Morph lag — unmorph.
        if pose in (31, 39, 40, 41, 42, 65):
            # Human uses brief crouch (42) before mid hop — only force unmorph
            # outside the hop band or after hop budget.
            if not (_MID_HOP_X[0] <= x <= _MID_HOP_X[1]) or mid_hop_done:
                unmorph(session)
                continue

        # Mid obstacle: crouch sink then short LEFT hop (tape ~f11104–11130).
        if (
            not mid_hop_done
            and _MID_HOP_X[0] <= x <= _MID_HOP_X[1]
            and _GATE_FLOOR_Y[0] <= y <= _GATE_FLOOR_Y[1]
        ):
            if grounded and pose not in (42, 40):
                hold(session, 4, "DOWN", reason=f"{label}_mid_crouch")
            # Hop pulse
            for _ in range(16):
                st = hold(session, 1, "LEFT", "B", "A", reason=f"{label}_mid_hop")
                if st.room_id == ROOM_ICE_ACID:
                    break
                if int(st.samus_x) < _MID_HOP_X[0] - 10:
                    break
            # Coast
            for _ in range(24):
                st = hold(session, 1, "LEFT", "B", reason=f"{label}_mid_coast")
                if st.room_id == ROOM_ICE_ACID or int(st.samus_x) < 780:
                    break
            mid_hop_done = True
            continue

        # Near left door: beam + walk in.
        if x <= 100:
            phase = frame % 14
            if phase < 3:
                hold(session, 1, "LEFT", "X", reason=f"{label}_door_shot")
            else:
                hold(session, 1, "LEFT", "B", reason=f"{label}_door_run")
            continue

        # Default floor dash: shoot while running (enemies on shelves).
        # No open-loop A — jumping into spin sticks on early pillars without Speed.
        phase = frame % 20
        if phase < 3:
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_run_shot")
        else:
            hold(session, 1, "LEFT", "B", reason=f"{label}_run")
    else:
        raise TimeoutError(
            f"{label}: Acid Room missed: {session.state} "
            f"(need Speed loadout if stuck near x≈1045; mid hop ~x885)"
        )

    state = wait_ordinary_room(
        session,
        ROOM_ICE_ACID,
        settle_frames=_ACID_SETTLE,
        label=label,
    )
    unmorph(session)
    for _ in range(40):
        st = hold(session, 1, reason=f"{label}_stand")
        if (
            int(st.velocity_y) == 0
            and int(st.pose) in STANDING_POSES
            and int(st.door_transition) == 0
        ):
            return st
    return state


# Without Speed Booster (PRKD gets Ice first): each ceiling piston (enemy $D4FF at
# x 1544 and 1032) starts lowering about 100 px before Samus reaches it, so we
# mockball at full horizontal run speed straight under both pistons, then unmorph
# and shoot the left blue door (r38, c49) on the run.
_PISTON_Y = ((0x0F7E, 4), (0x0FBE, 4))
_ICE_GATE_LEFT_DOOR_TILE = 0x10002 + 2 * (38 * 112 + 49)
ICE_GATE_TO_ACID_NO_SPEED = BeamSpec(
    room=ROOM_ICE_GATE,
    guide=((1747, 651), (1560, 655), (1500, 655), (1100, 655), (1000, 655), (790, 640)),
    chords=("L", "L+B", "L+A", "L+B+A", "D", "L+D", "L+B+D", "D+A", "L+D+A", "U", "L+U", "-",
            "L+X", "L+B+X"),
    # 500/40 lost every line through the pistons from a mid-air hand-over (2026-12-09 chain).
    goal="door", goal_x=(760, 800), goal_y=(600, 680), chunk=2, width=800, per_cell=60,
    tube=60.0, max_frames=700, max_damage=40, energy_weight=8.0, smooth=True, watch=_PISTON_Y,
)


def _try_ice_gate_continuous_mockball(session: ControllerSession, label: str) -> bool:
    """Arm-pump sprint under Piston 1 standing, then save/restore mockball Piston 2 -> Acid door."""
    from retro_harness.actions import snes_action
    from super_metroid.ram import GS_ORDINARY

    env = getattr(session, "env", None)
    if env is None:
        return False

    a_lb = snes_action("LEFT", "B")
    a_lbl = snes_action("LEFT", "B", "L")
    a_lba = snes_action("LEFT", "B", "A")
    a_ba_d = snes_action("B", "A", "DOWN")
    a_ba = snes_action("B", "A")
    a_lbu = snes_action("LEFT", "B", "UP")
    a_lbx = snes_action("LEFT", "B", "X")
    a_lbax = snes_action("LEFT", "B", "A", "X")

    def _u16(addr: int) -> int:
        ram = env.data.memory.blocks[0x7E0000]
        return int(ram[addr]) | (int(ram[addr + 1]) << 8)

    # Save entry state in case the sprint+mockball misses and we need the beam fallback.
    entry_snap = env.em.get_state()
    prefix_acts: list = []

    # Arm-pump LEFT+B straight under Piston 1 (x=1544) at ~5.75 px/f until approaching Piston 2 (x<=1165).
    for i in range(180):
        sx = _u16(0x0AF6)
        if sx <= 1165:
            break
        act = a_lbl if i % 2 == 0 else a_lb
        env.em.set_button_mask(act, 0)
        env.em.step()
        prefix_acts.append(act)
    else:
        env.em.set_state(entry_snap)
        env.data.update_ram()
        return False

    # Verify we actually cleared Piston 1 and didn't stall on it.
    if _u16(0x0AF6) > 1165 or _u16(0x0A1C) in (137, 138):
        env.em.set_state(entry_snap)
        env.data.update_ram()
        return False

    snap = env.em.get_state()
    best: tuple[int, list] | None = None

    for jf in (1, 2):
        for extra_rf in range(0, 18, 2):
            for af in range(7, 14):
                env.em.set_state(snap)
                acts: list = []

                def _do(act, n: int = 1) -> None:
                    for _ in range(n):
                        env.em.set_button_mask(act, 0)
                        env.em.step()
                        acts.append(act)

                for i in range(extra_rf):
                    _do(a_lbl if i % 2 == 0 else a_lb, 1)
                _do(a_lba, jf)
                _do(a_lb, af)
                _do(a_ba_d, 1)
                _do(a_ba, 2)
                _do(a_ba_d, 1)

                ok = False
                for _ in range(42):
                    _do(a_lba, 1)
                    if _u16(0x0AF6) <= 1020:
                        ok = True
                        break
                if not ok:
                    continue

                shot_fired = False
                for k in range(65):
                    if best is not None and len(acts) >= best[0]:
                        break
                    room = _u16(0x079B)
                    gs = _u16(0x0998)
                    if room == ROOM_ICE_ACID or gs != GS_ORDINARY:
                        best = (len(acts), acts)
                        break
                    pose = _u16(0x0A1C)
                    dopen = (_u16(_ICE_GATE_LEFT_DOOR_TILE) >> 12) == 0
                    if pose in (29, 30, 31, 49, 50, 65, 121, 122, 39, 40, 41, 42):
                        _do(a_lbu if k % 2 == 0 else a_lb, 1)
                    elif not dopen and not shot_fired:
                        _do(a_lbx, 1)
                        shot_fired = True
                    elif not dopen and k % 8 == 0:
                        _do(a_lbx, 1)
                    else:
                        _do(a_lbl if k % 2 == 0 else a_lb, 1)
        if best is not None:
            break

    env.em.set_state(entry_snap)
    env.data.update_ram()
    if best is None:
        return False

    total_acts = prefix_acts + best[1]
    print(f"[{label}] arm-pump + Piston-2 mockball: door trigger in {len(total_acts)}f", flush=True)
    for act in total_acts:
        session.step(act, f"{label}_mockball")
    return True


def play_prkd_ice_gate_to_acid(session: ControllerSession) -> SuperMetroidState:
    """PRKD row 84: Ice Gate east entry to the Acid room without Speed Booster."""
    from super_metroid.routes.controller_common import is_morph

    label = "prkd_ice_gate_to_acid"
    require_room(session, ROOM_ICE_GATE, label)
    if is_morph(session.state.pose):
        unmorph(session)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_cancel_beam")
        if int(session.state.selected_item) != 0:
            select_weapon(session, 0)
    if not _try_ice_gate_continuous_mockball(session, label):
        play_beam(session, ICE_GATE_TO_ACID_NO_SPEED, label=label)
    return wait_ordinary_room(session, ROOM_ICE_ACID, settle_frames=_ACID_SETTLE, label=label)


__all__ = ["ICE_GATE_TO_ACID_NO_SPEED", "play_ice_gate_to_acid", "play_prkd_ice_gate_to_acid"]
