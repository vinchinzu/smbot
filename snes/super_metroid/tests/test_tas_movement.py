from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest

from super_metroid.paths import INTEGRATION_DIR, RECORDINGS_DIR
from super_metroid.tas.lsmv import parse_lsmv
from super_metroid.tas.movement_inputs import ButtonEdit, edit_lsmv
from super_metroid.tas.movement_report import analyze
from super_metroid.tas.movement_trace import BYTES, CLIMB_EDGE, WORDS, assemble, tape_trace


def test_movie_edits_preserve_ports_and_check_that_input_changes(tmp_path: Path):
    source, edited = tmp_path / "source.lsmv", tmp_path / "edited.lsmv"
    with ZipFile(source, "w") as archive:
        archive.writestr("coreversion", "native")
        archive.writestr("input",
                         b"F. 0 0|.......rA...|B...........\r\n"
                         b"F. 0 0|......lr....|............\r\n"
                         b"F. 0 0|......l.....|.........X..\r\n")
    edit_lsmv(source, edited, [ButtonEdit("A", 0, 1, shift=1), ButtonEdit("LEFT", 1, 2)])
    assert parse_lsmv(edited).raw_p1 == [".......r....", ".......rA...", "......l....."]
    with ZipFile(edited) as archive:
        assert archive.read("coreversion") == b"native"
        assert archive.read("input").splitlines(keepends=True)[2].endswith(b"|.........X..\r\n")
    with pytest.raises(ValueError, match="did not change"):
        edit_lsmv(source, edited, [ButtonEdit("X", 0, 1)])
    with pytest.raises(ValueError, match="outside"):
        ButtonEdit("LEFT", 0, 2, shift=-1).apply(np.zeros((3, 12), dtype=np.uint8))


def state(frame, room, *, pad=0, gs=8, transition=0, **details):
    return {**dict.fromkeys(WORDS | BYTES, 0), "frame": frame, "room_id": room,
            "pad": pad, "gs": gs, "door_transition": transition, **details}


def test_analysis_groups_neutral_and_keeps_kick_press_out_of_prior_jump():
    rows = [
        state(10, 1), state(11, 2, gs=11, transition=1), state(12, 2),
        state(13, 2, pad=0x180, x=10, x_sub=65535, vertical_direction=1, movement_type=3),
        state(14, 2, pad=0x180, x=11, x_sub=0, vertical_direction=1, movement_type=3),
        state(15, 2, x=11, x_sub=0, vertical_direction=2, movement_type=3, animation_frame=11),
        state(16, 2, pad=0x280, vertical_direction=1, movement_type=20),
        state(17, 2, gs=9), state(18, 3, gs=11, transition=1), state(19, 3),
    ]
    masks = [0, 0, 0x180, 0x180, 0, 0x280, 0, 0, 0]
    trace = assemble(rows, masks, offset=-1, edge=(1, 2, 3), provenance={}, geometry=None)
    assert trace["inputs"][3]["input_index"] == 12
    assert trace["inputs"][3]["dx_16_16"] == 1
    assert trace["inputs"][6]["sample_matches"] is True
    analysis = analyze(trace)
    assert sum(run["stop"] - run["start"] for run in analysis["button_runs"]) == len(masks)
    assert [run["buttons"] for run in analysis["button_runs"] if run["start"] == 14] == [[]]
    assert [(jump["kind"], jump["a_held"]) for jump in analysis["jumps"]] == [
        ("launch", [[12, 14]]), ("wall_kick", [[15, 16]])]
    assert trace["alignment"]["visit_settled_post"] == [5, 5]


@pytest.mark.rom
def test_v7_movement_trace_matches_natural_pit_climb_and_parlor():
    stem = RECORDINGS_DIR / "speed_benchmarks" / "master_tape_grapple_skip_v7_row204_clean"
    if not (INTEGRATION_DIR / "rom.sfc").is_file() or not stem.with_suffix(".npz").is_file():
        pytest.skip("needs the local vanilla ROM and V7 tape pair")
    trace = tape_trace(stem, 27, 28, CLIMB_EDGE)
    (visit,) = trace["visits"]
    assert (visit["frames"], visit["dwell_frames"], visit["transition_frames"]) == (2001, 1829, 172)
    assert trace["alignment"]["visit_settled_post"] == [1829, 1829]
    assert (visit["start"]["x"], visit["start"]["y"], visit["start"]["vertical_direction"]) == (472, 2157, 2)
    assert visit["door_start"]["door"] == 0x8B3E
    assert trace["geometry"]["width"] == 48
    assert trace["provenance"]["endpoint_resources"]["health"] == 89
    assert any(e["events"].get("ceiling_tile_change", False) is None for e in analyze(trace)["events"])
