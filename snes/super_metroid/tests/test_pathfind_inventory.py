"""ROM-free tests for inventory-aware $7F pathfinding, segment climbing, and randomized door exits."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from super_metroid.door_kinematics import DoorExitTrace
from super_metroid.ram import FACING_LEFT, GameplayPhase, parse_state
from super_metroid.rooms.pathfind import (
    GuideLeg,
    InventoryCaps,
    _compress_path,
    _grid_path,
    _nearest_open,
    build_guide_legs,
    clip_and_bts_from_wram,
    grid_path_inventory,
    inventory_caps_from_state,
)
from super_metroid.routes.skills import beam, door_exit, race


# ------------------------------------------------------------ pathfind tests
def _open_box(width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
    """Bordered solid (0x8) room with open air (0x0) interior."""
    clip = np.zeros((height, width), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[-1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, -1] = 0x8
    bts = np.zeros((height, width), dtype=np.uint8)
    return clip, bts


def test_legacy_pathfind_functions_unchanged() -> None:
    grid = [
        [1, 1, 1, 1],
        [1, 0, 0, 1],
        [1, 0, 0, 1],
        [1, 1, 1, 1],
    ]
    assert _nearest_open(grid, (0, 0)) == (1, 1)
    path = _grid_path(grid, (1, 1), (2, 2))
    assert path is not None and path[0] == (1, 1) and path[-1] == (2, 2)
    assert _compress_path([(0, 0), (1, 0), (2, 0), (2, 1)]) == [[0, 0], [2, 0], [2, 1]]


def test_inventory_caps_from_state_reads_bitmasks_and_ammo() -> None:
    empty = SimpleNamespace(
        collected_items=0,
        equipped_items=0,
        collected_beams=0,
        equipped_beams=0,
        missiles=0,
        super_missiles=0,
        power_bombs=0,
    )
    caps0 = inventory_caps_from_state(empty)
    assert caps0 == InventoryCaps(wall_jump=True)

    full = SimpleNamespace(
        collected_items=0x0001 | 0x0004 | 0x0008 | 0x0020 | 0x0100 | 0x0200 | 0x1000 | 0x2000 | 0x4000,
        equipped_items=0,
        collected_beams=0x0001 | 0x0002 | 0x1000,
        equipped_beams=0,
        missiles=10,
        super_missiles=5,
        power_bombs=3,
    )
    caps = inventory_caps_from_state(full)
    assert caps.varia and caps.morph and caps.screw_attack and caps.gravity
    assert caps.hi_jump and caps.space_jump and caps.bombs and caps.speed_booster and caps.grapple
    assert caps.wave and caps.ice and caps.charge
    assert caps.missiles and caps.supers and caps.power_bombs and caps.wall_jump


def test_clip_and_bts_from_wram_decodes_7f_layout() -> None:
    wram = np.zeros(0x20000, dtype=np.uint8)
    width, height = 4, 3
    wram[0x07A5] = width
    wram[0x07A7] = height

    # Write a few tile words at $7F:0002 (offset 0x10002) and BTS at $7F:6402 (offset 0x16402)
    tiles = {
        (0, 0): (0x8, 0x00),  # solid
        (1, 1): (0xC, 0x0A),  # super block
        (2, 1): (0x5, 0xFF),  # horizontal ext -1
        (3, 2): (0x9, 0x02),  # door transition
    }
    for (x, y), (clip_val, bts_val) in tiles.items():
        idx = y * width + x
        word = (clip_val << 12) | 0x0123
        wram[0x10002 + 2 * idx] = word & 0xFF
        wram[0x10002 + 2 * idx + 1] = (word >> 8) & 0xFF
        wram[0x16402 + idx] = bts_val

    w, h, clip, bts = clip_and_bts_from_wram(wram)
    assert (w, h) == (4, 3)
    assert clip.shape == (3, 4) and bts.shape == (3, 4)
    for (x, y), (clip_val, bts_val) in tiles.items():
        assert int(clip[y, x]) == clip_val
        assert int(bts[y, x]) == bts_val

    small = np.zeros(0x2000, dtype=np.uint8)
    small[0x07A5] = 4
    small[0x07A7] = 3
    with pytest.raises(ValueError, match="WRAM buffer too small"):
        clip_and_bts_from_wram(small)


def test_slopes_doors_crumble_and_spikes() -> None:
    clip, bts = _open_box(10, 6)
    # Place slope (0x1) and door transition (0x9) along the floor row y=4
    clip[4, 3] = 0x1
    clip[4, 4] = 0x3  # conveyor
    clip[4, 8] = 0x9  # door transition
    path = grid_path_inventory(clip, (1, 4), (8, 4), bts=bts)
    assert path is not None and path[-1] == (8, 4)
    assert (3, 4) in path

    # Crumble (0xB) is traversable, but open floor is preferred when equal distance
    clip2, bts2 = _open_box(8, 6)
    clip2[3, :] = 0x8  # divider with two equal corridors: y=2 (crumble) vs y=4 (open)
    clip2[3, 1] = 0x0
    clip2[3, 6] = 0x0
    clip2[2, 3] = 0xB
    # Make y=2 corridor 2 tiles tall so morph isn't needed
    clip2, bts2 = _open_box(8, 8)
    clip2[4, 2:6] = 0x8
    clip2[3, 3] = 0xB  # upper corridor y=3 has crumble
    path2 = grid_path_inventory(clip2, (1, 4), (6, 4), bts=bts2)
    assert path2 is not None
    assert (3, 3) not in path2  # took lower open corridor instead of crumble

    # Spikes (0xA) blocked by default, passable when allow_spikes=True
    clip3, bts3 = _open_box(8, 6)
    clip3[1:5, 4] = 0xA
    assert grid_path_inventory(clip3, (2, 4), (6, 4), bts=bts3, allow_spikes=False) is None
    spike_path = grid_path_inventory(clip3, (2, 4), (6, 4), bts=bts3, allow_spikes=True)
    assert spike_path is not None and any(x == 4 for x, _y in spike_path)


def test_extensions_5_and_d_inherit_anchor_traversability() -> None:
    clip, bts = _open_box(10, 7)
    # Vertical wall at x=5, rows 1..5
    clip[1:6, 5] = 0x8
    # Put a 2x2 Super Missile block anchored at (4, 3):
    # (4,3)=0xC bts=0x0A, (5,3)=0x5 bts=-1, (4,4)=0xD bts=-1, (5,4)=0xD bts=-1 (chains to (5,3)->(4,3))
    clip[3, 4] = 0xC
    bts[3, 4] = 0x0A
    clip[3, 5] = 0x5
    bts[3, 5] = 0xFF
    clip[4, 4] = 0xD
    bts[4, 4] = 0xFF
    clip[4, 5] = 0xD
    bts[4, 5] = 0xFF

    assert grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=InventoryCaps(supers=False)) is None
    ok = grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=InventoryCaps(supers=True))
    assert ok is not None and any(x == 5 for x, _y in ok)

    # Solid anchor (0x8) referenced by 0x5 stays solid!
    clip_solid, bts_solid = _open_box(10, 6)
    clip_solid[1:5, 5] = 0x8
    clip_solid[3, 4] = 0x8
    clip_solid[3, 5] = 0x5
    bts_solid[3, 5] = 0xFF
    assert grid_path_inventory(clip_solid, (2, 4), (7, 4), bts=bts_solid, caps=InventoryCaps(morph=True)) is None

    # Door cap (0xC bts=0x40) with vertical extensions (0xD) is shootable
    clip_door, bts_door = _open_box(10, 7)
    clip_door[1:6, 5] = 0x8
    clip_door[2, 5] = 0xC
    bts_door[2, 5] = 0x40
    clip_door[3, 5] = 0xD
    bts_door[3, 5] = 0xFF  # -1 -> (5, 2)
    clip_door[4, 5] = 0xD
    bts_door[4, 5] = 0xFE  # -2 -> (5, 2)
    ok_door = grid_path_inventory(clip_door, (2, 4), (7, 4), bts=bts_door, caps=InventoryCaps())
    assert ok_door is not None


@pytest.mark.parametrize(
    ("clip_val", "bts_val", "need_cap", "other_cap"),
    [
        (0xC, 0x08, InventoryCaps(power_bombs=True), InventoryCaps(bombs=True, supers=True)),
        (0xC, 0x0A, InventoryCaps(supers=True), InventoryCaps(missiles=True, power_bombs=True)),
        (0xC, 0x0C, InventoryCaps(speed_booster=True), InventoryCaps(screw_attack=True)),
        (0xC, 0x0E, InventoryCaps(screw_attack=True), InventoryCaps()),
        (0xC, 0x0F, InventoryCaps(speed_booster=True), InventoryCaps()),
        (0xE, 0x00, InventoryCaps(grapple=True), InventoryCaps()),
        (0xF, 0x00, InventoryCaps(bombs=True), InventoryCaps()),
        (0xF, 0x00, InventoryCaps(power_bombs=True), InventoryCaps()),
    ],
)
def test_breakable_block_bts_gating(
    clip_val: int,
    bts_val: int,
    need_cap: InventoryCaps,
    other_cap: InventoryCaps,
) -> None:
    clip, bts = _open_box(10, 6)
    clip[1:5, 5] = 0x8
    # 2-tile tall breakable gate so morph isn't required
    clip[3, 5] = clip_val
    bts[3, 5] = bts_val
    clip[4, 5] = clip_val
    bts[4, 5] = bts_val

    assert grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=other_cap) is None
    path = grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=need_cap)
    assert path is not None and any(x == 5 for x, _y in path)


def test_grapple_solid_bts_and_shot_block_always_shootable() -> None:
    clip, bts = _open_box(10, 6)
    clip[1:5, 5] = 0x8
    clip[3:5, 5] = 0xE
    bts[3:5, 5] = 0x03  # solid grapple anchor, not breakable
    assert grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=InventoryCaps(grapple=True)) is None

    # Regular shot block (0xC bts=0x00) requires no special inventory
    clip[3:5, 5] = 0xC
    bts[3:5, 5] = 0x00
    assert grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=InventoryCaps()) is not None


def test_morph_tunnel_gating_and_standing_preference() -> None:
    # 1-tile-tall morph tunnel through a wall at x=5, y=4
    clip, bts = _open_box(10, 6)
    clip[1:5, 5] = 0x8
    clip[4, 5] = 0x0  # (5,3) is 0x8 and (5,5) is 0x8 -> 1-block-tall morph corridor

    assert grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=InventoryCaps(morph=False)) is None
    path = grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=InventoryCaps(morph=True))
    assert path is not None and (5, 4) in path

    legs = build_guide_legs(clip, (2 * 16 + 8, 4 * 16 + 8), (7 * 16 + 8, 4 * 16 + 8), bts=bts, caps=InventoryCaps(morph=True))
    assert len(legs) == 1
    assert legs[0].needs_morph is True

    # When both a standing (2-tile) passage and a morph tunnel exist at equal distance, prefer standing
    clip2, bts2 = _open_box(10, 8)
    clip2[1:7, 5] = 0x8
    clip2[5, 5] = 0x0  # 1-tile morph tunnel at y=5 (above (5,4)=0x8, below (5,6)=0x8? Wait: (5,6) is 0x8 below)
    clip2[6, 5] = 0x8
    clip2[2, 5] = 0x0  # 2-tile standing opening at y=2..3
    clip2[3, 5] = 0x0
    path2 = grid_path_inventory(clip2, (2, 4), (7, 4), bts=bts2, caps=InventoryCaps(morph=True))
    assert path2 is not None
    assert (5, 5) not in path2


def test_build_guide_legs_splits_up_then_down_and_down_then_up() -> None:
    # Build an inverted-U alcove (like Bubble Mountain n6): climb up left shaft, cross top, drop down right shaft
    clip, bts = _open_box(14, 12)
    # Central pillar separating left shaft (x=2..4) and right shaft (x=9..11), open across top y=1..3
    clip[4:11, 5:9] = 0x8
    # Put a bomb block at the bottom of the right shaft so only Leg 2 flags needs_bomb
    clip[9, 9:12] = 0xF
    clip[10, 9:12] = 0xF

    start_px = (2 * 16 + 8, 10 * 16 + 8)
    target_px = (11 * 16 + 8, 10 * 16 + 8)
    legs = build_guide_legs(
        clip, start_px, target_px, bts=bts, caps=InventoryCaps(bombs=True), goal_radius_px=16,
    )
    assert len(legs) == 2
    assert isinstance(legs[0], GuideLeg)
    assert legs[0].ascending is True
    assert legs[0].needs_bomb is False
    assert legs[1].ascending is False
    assert legs[1].needs_bomb is True
    # Handoff continuity: leg 0 ends where leg 1 begins
    assert legs[0].guide[-1] == legs[1].guide[0]
    assert legs[1].goal_x == (legs[1].guide[-1][0] - 16, legs[1].guide[-1][0] + 16)
    assert legs[1].goal_y == (legs[1].guide[-1][1] - 16, legs[1].guide[-1][1] + 16)

    # Down-then-up U-valley splits into descending leg + ascending leg
    clip_u, bts_u = _open_box(14, 12)
    clip_u[1:8, 5:9] = 0x8  # ceiling pillar separating left shaft and right shaft, open at bottom y=8..10
    legs_u = build_guide_legs(
        clip_u, (2 * 16 + 8, 2 * 16 + 8), (11 * 16 + 8, 2 * 16 + 8), bts=bts_u,
    )
    assert len(legs_u) == 2
    assert legs_u[0].ascending is False
    assert legs_u[1].ascending is True

    # Pure climb stays 1 ascending leg
    clip_c, bts_c = _open_box(6, 12)
    legs_c = build_guide_legs(clip_c, (2 * 16 + 8, 10 * 16 + 8), (2 * 16 + 8, 2 * 16 + 8), bts=bts_c)
    assert len(legs_c) == 1 and legs_c[0].ascending is True


# ------------------------------------------------------------ beam.py tests
def _spec(**kw: Any) -> beam.BeamSpec:
    base = dict(
        room=0xA7DE,
        guide=((100, 300), (100, 100), (200, 100), (200, 300)),
        chords=("R",),
        goal_x=(190, 210),
        goal_y=(290, 310),
    )
    return beam.BeamSpec(**(base | kw))


def _feat(**kw: Any) -> dict[str, Any]:
    return {
        "x": 100.0,
        "y": 300.0,
        "gs": 8,
        "room": 0xA7DE,
        "E": 99,
        "pose": 1,
        "vdir": 0,
        "mx": 0,
        "spd": 0.0,
        "yspd": 0.0,
    } | kw


def test_segment_climbing_follow_and_rank(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = _spec(max_drop=32, miss_cost=60.0, segment_climbing=True)

    # On ascending segment: dropping 60px below footing fails held=False
    f0 = beam.start_footing(_feat(x=100.0, y=200.0))
    _f1, held_asc = beam.follow(spec, f0, _feat(x=100.0, y=260.0, vdir=2, yspd=2.0, pose=25), ascending=True)
    assert held_asc is False

    # On descending segment: dropping 60px below footing is allowed and resets fy=y without adding misses
    f_desc, held_desc = beam.follow(spec, f0, _feat(x=200.0, y=260.0, vdir=2, yspd=2.0, pose=25), ascending=False)
    assert held_desc is True
    assert f_desc.y == 260
    assert f_desc.misses == 0

    # In _rank: entering descending segment (seg 2: (200,100)->(200,300)) resets footing baseline and skips miss_cost
    cum = beam._guide_cum(spec.guide)
    stance_with_miss = beam.Footing(100, 100, True, 100, 2, False, False, 90)
    score_seg, _key, j_seg, new_stance = beam._rank(
        spec, cum, 1, 99, _feat(x=200.0, y=180.0, vdir=2, yspd=2.0, pose=25), stance_with_miss,
    )
    assert j_seg == 2
    assert new_stance.y == 180

    # Compare against legacy segment_climbing=False which charges miss_cost=60*2=120
    spec_legacy = replace(spec, segment_climbing=False)
    score_leg, _key2, _j2, leg_stance = beam._rank(
        spec_legacy, cum, 1, 99, _feat(x=200.0, y=180.0, vdir=2, yspd=2.0, pose=25), stance_with_miss,
    )
    assert leg_stance.y == 100
    assert score_seg == pytest.approx(score_leg + 120.0)


def test_segment_climbing_expand_and_footing_quota(monkeypatch: pytest.MonkeyPatch) -> None:
    # Guide: seg 0 climbs (100,300)->(100,100), seg 1 crosses (100,100)->(200,100), seg 2 drops (200,100)->(200,300)
    spec = _spec(chunk=1, max_drop=32, miss_cost=60.0, footing_quota=0.5, segment_climbing=True)
    env = SimpleNamespace(em=SimpleNamespace(set_state=lambda _: None), get_ram=lambda: None)
    monkeypatch.setattr(beam, "_WORKER", dict(env=env, spec=spec, chords=[beam.chord("R")]))

    # Falling 60px below footing on seg 0 (ascending) is pruned
    f_start_asc = beam.start_footing(_feat(x=100.0, y=200.0))
    monkeypatch.setattr(beam, "_step", lambda *_: _feat(x=100.0, y=260.0, vdir=2, yspd=2.0, pose=25))
    _, _, _, hits_asc, cands_asc = beam._expand((0, b"s", None, f_start_asc, 0, (99, 0, None), None))
    assert hits_asc == [] and cands_asc == []

    # Falling 60px below footing on seg 2 (descending) is kept and resets footing y=260
    f_start_desc = beam.start_footing(_feat(x=200.0, y=200.0))
    monkeypatch.setattr(beam, "_step", lambda *_: _feat(x=200.0, y=260.0, vdir=2, yspd=2.0, pose=25))
    _, _, _, hits_desc, cands_desc = beam._expand((0, b"s", None, f_start_desc, 2, (99, 0, None), None))
    assert hits_desc == [] and len(cands_desc) == 1
    assert cands_desc[0][3].y == 260

    # Verify footing_quota in beam_search only reserves slots for ascending-segment candidates
    chosen_segs: list[int] = []

    class _QuotaPool:
        def __init__(self) -> None:
            self.step = 0

        def apply(self, fn: Any, args: tuple[Any, ...]) -> dict[str, Any]:
            return _feat(x=100.0, y=300.0)

        def map(self, fn: Any, batch: list[Any], chunksize: int = 1) -> list[Any]:
            self.step += 1
            if self.step == 1:
                # 3 candidates for width=2, footing_quota=0.5 (share=1):
                # - desc_high: on seg 2 (descending), highest score=100, very low y=50 (would win footed if unfiltered)
                # - desc_mid: on seg 2 (descending), score=90, y=60
                # - asc_low: on seg 0 (ascending), lower score=10, y=200 -> MUST get the 1 ascending footing_quota seat!
                cands = [
                    (100.0, (1, 1, 1, 0, 0, 0, 0, 99, None, None, 3, False), 2, beam.Footing(200, 50, False, 50, 0, False, False, 50), 0),
                    (90.0, (2, 2, 1, 0, 0, 0, 0, 99, None, None, 3, False), 2, beam.Footing(200, 60, False, 60, 0, False, False, 60), 0),
                    (10.0, (3, 3, 1, 0, 0, 0, 0, 99, None, None, 12, False), 0, beam.Footing(100, 200, False, 200, 0, False, False, 200), 0),
                ]
                return [(0, b"blob", 99, [], cands)]
            chosen_segs.extend(job[4] for job in batch)
            return [(i, b"blob", 99, [], []) for i in range(len(batch))]

        def close(self) -> None:
            pass

        def join(self) -> None:
            pass

    monkeypatch.setattr(beam, "get_pool", lambda key, jobs, factory: (_QuotaPool(), False))
    monkeypatch.setattr(beam, "_make_search_factory", lambda *a, **kw: "f")
    spec_q = _spec(width=2, chunk=1, max_frames=2, max_drop=32, footing_quota=0.5, segment_climbing=True)
    beam.beam_search(b"state", spec_q, keep=1)
    assert sorted(chosen_segs) == [0, 2]


def test_lookahead_segs_controls_progress_window() -> None:
    guide = ((0, 0), (30, 0), (60, 0), (90, 0), (120, 0), (150, 0))
    cum = beam._guide_cum(guide)
    spec_default = _spec(guide=guide, tube=48.0, lookahead_segs=3)
    spec_wide = _spec(guide=guide, tube=48.0, lookahead_segs=5)

    # Point at x=135 is on segment 4; from seg=0, lookahead=3 checks [0,1,2] (max x=90 -> dist 45)
    # whereas lookahead=5 checks [0,1,2,3,4] and snaps right onto seg 4 (dist 0)!
    _along3, j3, dist3 = beam._progress(spec_default, cum, 0, 135.0, 0.0)
    _along5, j5, dist5 = beam._progress(spec_wide, cum, 0, 135.0, 0.0)
    assert j3 == 2 and dist3 == pytest.approx(45.0)
    assert j5 == 4 and dist5 == pytest.approx(0.0)


def test_inventory_chords_and_watch() -> None:
    base = beam.inventory_chords(InventoryCaps())
    assert "-" in base and "L+B+A" in base and "L+X" in base
    assert "L+A/L/L" not in base
    assert "D/-/-" not in base
    assert "X/-/-" not in base
    assert "SE/-/-" not in base

    # Full capabilities + all leg flags
    full_caps = InventoryCaps(space_jump=True, morph=True, bombs=True)
    chords = beam.inventory_chords(
        full_caps,
        ascending=True,
        needs_morph=True,
        needs_bomb=True,
        needs_shoot=True,
        needs_select=True,
    )
    for expected in ("L+A/L/L", "R+A/R/R", "A/-/-", "D/-/-", "D+A", "U/-/-", "D+L", "D+R",
                     "X/-/-", "L+X/L/L", "R+X/R/R", "SE/-/-", "Y/-/-"):
        assert expected in chords
    # Every chord parses cleanly via chord_cycle
    for c in chords:
        arr = beam.chord_cycle(c)
        assert arr.ndim == 2 and arr.shape[1] == 12

    # Gating: needs_morph without morph capability does NOT add morph chords
    no_morph = beam.inventory_chords(InventoryCaps(morph=False, bombs=False), needs_morph=True, needs_bomb=True)
    assert "D/-/-" not in no_morph
    assert "X/-/-" not in no_morph

    assert beam.inventory_watch() == ()
    assert beam.inventory_watch(needs_select=True) == ((0x09D2, 1),)
    assert beam.inventory_watch(needs_speed=True) == ((0x0B3E, 1), (0x0A68, 4))
    assert beam.inventory_watch(needs_spikes=True) == ((0x18A8, 4),)
    assert beam.inventory_watch(needs_select=True, needs_speed=True, needs_spikes=True) == (
        (0x09D2, 1),
        (0x0B3E, 1),
        (0x0A68, 4),
        (0x18A8, 4),
    )


def test_beam_and_race_rom_path_plumbing(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_keys: list[tuple[Any, ...]] = []
    seen_factory_args: list[tuple[Any, ...]] = []

    class _FakePool:
        def apply(self, fn: Any, args: tuple[Any, ...]) -> dict[str, Any]:
            return _feat(x=100.0, y=300.0)

        def map(self, fn: Any, batch: list[Any], chunksize: int = 1) -> list[Any]:
            # Return immediate hit on first node
            return [(0, b"blob", 99, [(0, 1, 99, _feat(x=200.0, y=300.0))], [])]

        def close(self) -> None:
            pass

        def join(self) -> None:
            pass

    def _fake_get_pool(key: tuple[Any, ...], jobs: int, factory: Any) -> tuple[_FakePool, bool]:
        seen_keys.append(key)
        return _FakePool(), False

    def _fake_make_factory(backend: str, *, skip_dsp: bool, rom_path: str | None) -> str:
        seen_factory_args.append((backend, skip_dsp, rom_path))
        return "factory"

    monkeypatch.setattr(beam, "get_pool", _fake_get_pool)
    monkeypatch.setattr(beam, "_make_search_factory", _fake_make_factory)

    spec = _spec(rom_path="/tmp/rando_seed.sfc", max_frames=3, extra_frames=0)
    hits = beam.beam_search(b"snes9x_state", spec, keep=1)
    assert len(hits) == 1
    assert seen_keys == [("snes9x", True, "/tmp/rando_seed.sfc")]
    assert seen_factory_args == [("snes9x", True, "/tmp/rando_seed.sfc")]

    # ClearSpec accepts rom_path
    cspec = beam.ClearSpec(room=0x91F8, targets=(0xE4BF,), exit_x=100, rom_path="/tmp/rando_seed.sfc")
    assert cspec.rom_path == "/tmp/rando_seed.sfc"

    # race_map inherits rom_path from session.env.rom_path through the production get_pool path
    captured_race: list[tuple[Any, Any]] = []

    class _FakeRacePool:
        def close(self) -> None:
            pass

        def join(self) -> None:
            pass

        def map(self, fn: Any, tasks: list[Any], chunksize: int = 1) -> list[Any]:
            return [42 for _ in tasks]

    def _fake_race_get_pool(key: Any, jobs: int, factory: Any) -> tuple[_FakeRacePool, bool]:
        captured_race.append((key, factory.rom_path))
        return _FakeRacePool(), True

    monkeypatch.setattr(race, "get_pool", _fake_race_get_pool)
    fake_session = SimpleNamespace(
        env=SimpleNamespace(em=SimpleNamespace(get_state=lambda: b"state"), rom_path="/tmp/rando_seed.sfc"),
        state=None,
    )
    res = race.race_map(fake_session, lambda env, job: job, [1, 2])
    assert res == [42, 42]
    assert captured_race == [(("snes9x", True, "/tmp/rando_seed.sfc"), "/tmp/rando_seed.sfc")]


# ------------------------------------------------------------ door_exit tests
class _FakeSession:
    def __init__(self, state: Any, transitions: list[Any]) -> None:
        self.state = state
        self.frame = int(state.frame)
        self._transitions = list(transitions)
        self._idx = 0

    def step(self, action: np.ndarray, reason: str = "") -> Any:
        del action, reason
        self.frame += 1
        if self._idx < len(self._transitions):
            self.state = self._transitions[self._idx]
            self._idx += 1
        else:
            self.state = replace(self.state, frame=self.frame)
        return self.state


def test_dash_exit_horizontal_randomized_exit_when_allowed_rooms_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = replace(
        parse_state(np.zeros(0x10000, dtype=np.uint8)),
        room_id=0x91F8,
        game_state=8,
        phase=GameplayPhase.ORDINARY_GAMEPLAY,
        health=99,
        facing=FACING_LEFT,
        movement_type=1,
        pose=10,
        samus_x=100,
        samus_y=187,
    )
    # Door transitions to an arbitrary randomized destination room 0xBEEF!
    transitions = [
        replace(base, frame=1, samus_x=60),
        replace(base, frame=2, samus_x=20, game_state=9, door_transition=1),
        replace(base, frame=3, room_id=0xBEEF, game_state=11, door_transition=1),
        replace(base, frame=4, room_id=0xBEEF, samus_x=900, samus_y=200, game_state=8, door_transition=0),
    ]

    def _hold(sess: Any, frames: int, *buttons: str, reason: str = "") -> Any:
        for _ in range(frames):
            sess.step(np.zeros(12, dtype=np.int8), reason)
        return sess.state

    monkeypatch.setattr(door_exit, "hold", _hold)

    # With allowed_rooms=None and target_room=None, any room != start_room_id succeeds
    traces: list[DoorExitTrace] = []
    out = door_exit.dash_exit_horizontal(
        _FakeSession(base, transitions),
        None,
        door_exit.HorizontalDoorExitConfig(direction="LEFT", allowed_rooms=None, timeout=20),
        label="rando_exit",
        trace_out=traces,
    )
    assert out.room_id == 0xBEEF
    assert traces[0].target_room == 0xBEEF
    assert traces[0].room_flip_frame == 3
    assert traces[0].settled_frame == 4

    # Death is still guarded even when allowed_rooms=None
    dead_transitions = [
        replace(base, frame=1, health=0, phase=GameplayPhase.DEATH_OR_GAME_OVER),
    ]
    with pytest.raises(RuntimeError, match="Samus died"):
        door_exit.dash_exit_horizontal(
            _FakeSession(base, dead_transitions),
            None,
            door_exit.HorizontalDoorExitConfig(direction="LEFT", allowed_rooms=None, timeout=20),
            label="rando_dead",
        )

    # Explicit allowed_rooms still rejects unexpected randomized rooms identically
    with pytest.raises(RuntimeError, match="unexpected room"):
        door_exit.dash_exit_horizontal(
            _FakeSession(base, transitions),
            0x92FD,
            door_exit.HorizontalDoorExitConfig(direction="LEFT", allowed_rooms=(0x91F8, 0x92FD), timeout=20),
            label="strict_exit",
        )
