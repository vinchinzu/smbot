"""R116 Amphitheatre / R117 Red Kihunter Shaft: follow the Sniq 3273M movie from a banked entry.

    amph_tas.py ROOM ENTRY_STATE [GOAL]      ROOM = B4E5 | B585 (run from repo root, guarded writes)
Prints where the follow stalls (state at the stall) or the settled frames.
"""
import sys

from retro_harness.env import read_state_bytes
from pathlib import Path
from super_metroid.dev.common import make_dev_env
from super_metroid.paths import TAS_SLICE_DIR
from super_metroid.routes.kpdr import tas_rooms as T
from super_metroid.routes.skills.race import RolloutSession
from super_metroid.routes.skills.tas_follow import TasRoom, play_tas_room
from super_metroid.splice.assemble import _guard_writes


def main() -> None:
    room = int(sys.argv[1], 16)
    leg = {0xB4AD: T.WORST_ROOM, 0xB4E5: T.AMPHITHEATRE}.get(room, T.RED_KIHUNTER)
    goal = int(sys.argv[3]) if len(sys.argv) > 3 else None
    env = make_dev_env(backend="snes9x"); env.reset()
    restore = _guard_writes(env)
    try:
        env.em.set_state(read_state_bytes(Path(sys.argv[2]))); env.data.update_ram()
        s = RolloutSession(env)
        chain = {0xB3A5: [T.FAST_PILLARS, T.PILLAR_ROOM, T.WORST_ROOM, T.AMPHITHEATRE, T.RED_KIHUNTER], 0xB457: [T.PILLAR_ROOM, T.WORST_ROOM, T.AMPHITHEATRE, T.RED_KIHUNTER],
                 0xB4AD: [T.WORST_ROOM, T.AMPHITHEATRE, T.RED_KIHUNTER], 0xB4E5: [T.AMPHITHEATRE, T.RED_KIHUNTER]}.get(room, [leg])
        try:
          for leg in chain:
            ref = TasRoom.load(leg.room, TAS_SLICE_DIR / leg.slices)
            ref = T.beam_first(ref, s.state.selected_item)
            steps = T.leg_steps(ref, leg)
            r = play_tas_room(s, ref, steps, dest=leg.dest, label="probe")
            print(hex(leg.room), "DONE", s.frame, hex(s.state.room_id), s.state.health, s.state.missiles, s.state.super_missiles, s.state.power_bombs, 'spark', s.state.shinespark_timer, 'x', s.state.samus_x, 'y', s.state.samus_y, 'pose', s.state.pose, 'vx', s.state.velocity_x)
        except TimeoutError as e:
            st = s.state
            print("STALL", e, "frame", s.frame, "x", st.samus_x, "y", st.samus_y, "pose", st.pose, "vx", st.velocity_x)
    finally:
        restore(); env.close()


if __name__ == "__main__":
    main()
