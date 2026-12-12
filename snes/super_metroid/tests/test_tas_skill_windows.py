from dataclasses import replace
import json
from pathlib import Path
import zipfile

import pytest

from super_metroid.tas.rle import expand_snes12_rle
from super_metroid.tas.skill_windows import Frame, alignment, extract, find_visits


def _trace():
    states = [
        (1, 8, 0), (2, 11, 1), (2, 8, 1), (2, 8, 0), (2, 8, 0), (2, 9, 0),
        (3, 11, 1), (3, 8, 1), (3, 8, 0), (1, 8, 0),
        (2, 11, 1), (2, 8, 0), (3, 11, 1), (3, 8, 0),
    ]
    return [Frame(i, room, gs, i * 2, 35, 25, door) for i, (room, gs, door) in enumerate(states)]


def test_room_window_uses_first_control_and_counts_transition():
    first, second = find_visits(_trace(), [1, 2, 3])
    assert (first.entry_flip.frame, first.start.frame, first.door_start.frame,
            first.exit_flip.frame, first.end.frame) == (1, 3, 5, 6, 8)
    assert first.report()["frames"] == 5
    assert first.report()["transition_frames"] == 3
    assert second.start.frame == 11
    assert not find_visits(_trace(), [3, 2, 1])
    with pytest.raises(ValueError, match="contiguous"):
        find_visits(_trace()[::2], [1, 2, 3])


def test_window_extract_uses_exclusive_end_and_explicit_input_offset(tmp_path: Path):
    path = tmp_path / "oracle.jsonl"
    trace = _trace()
    trace[4] = replace(trace[4], pad=0x0080)
    trace[8] = replace(trace[8], pad=0x8000)
    path.write_text("".join(json.dumps(point.__dict__) + "\n" for point in trace))
    movie = tmp_path / "movie.lsmv"
    rows = ["F. 0 0|............"] * 14
    rows[4] = "F. 0 0|........A..."
    rows[8] = "F. 0 0|B..........."
    rows[9] = "F. 0 0|.......r...."
    with zipfile.ZipFile(movie, "w") as archive:
        archive.writestr("input", "\n".join(rows))
    seed = extract(movie, path, [1, 2, 3], 0, 1)
    assert seed["input_window"] == [4, 9]
    assert seed["pad_clock_check"] == {"matches": 2, "samples": 2}
    actions = expand_snes12_rle(seed)
    assert len(actions) == 5 and actions[0][8] and actions[-1][0]
    assert not any(action[7] for action in actions)
    rows[5] = ".|............"
    with zipfile.ZipFile(movie, "w") as archive:
        archive.writestr("input", "\n".join(rows))
    with pytest.raises(ValueError, match="frame-aligned"):
        extract(movie, path, [1, 2, 3], 0, 1)


def test_alignment_requires_room_pose_and_door_phase():
    live = [Frame(80, 2, 8, 8, 35, 25, door=9, vertical_direction=1)]
    authored = [
        Frame(40, 3, 8, 8, 35, 25, door=9),
        Frame(41, 2, 8, 8, 35, 26, door=9),
        Frame(42, 2, 8, 8, 35, 25, door_transition=1, door=9),
        Frame(43, 2, 8, 8, 35, 25, door=10),
        Frame(44, 2, 8, 8, 35, 25, door=9, vertical_direction=2),
        Frame(45, 2, 8, 10, 35, 25, door=9, vertical_direction=1),
    ]
    (join,) = alignment(live, authored)
    assert (join["lead"], join["skip"], join["distance"]) == (0, 5, 2)
