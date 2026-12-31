"""Unit and ROM tests for the Map Rando Insane+ Showcase pipeline."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
import subprocess

import numpy as np
import pytest

from retro_harness.controls import SNES_A, SNES_B, SNES_DOWN, SNES_LEFT, SNES_RIGHT, SNES_UP
from super_metroid import ram
from super_metroid.maprando import showcase


def _make_telemetry(
    *,
    frame: int = 0,
    room_id: int = 0x95FF,
    game_state: int = 8,
    x: int = 100,
    y: int = 200,
    vx: float = 0.0,
    vy: float = 0.0,
    hp: int = 99,
    max_hp: int = 99,
    pose: int = 0x0001,
    movement_type: int = 0x00,
    speed_counter: int = 0,
    speed_flag: int = 0,
    shinespark_timer: int = 0,
    collected_items: int = 0,
    collected_beams: int = 0,
    max_missiles: int = 0,
    max_supers: int = 0,
    max_power_bombs: int = 0,
    item_bits_count: int = 0,
) -> showcase.FrameTelemetry:
    return showcase.FrameTelemetry(
        frame=frame,
        room_id=room_id,
        game_state=game_state,
        x=x,
        y=y,
        vx=vx,
        vy=vy,
        hp=hp,
        max_hp=max_hp,
        reserve_hp=0,
        pose=pose,
        movement_type=movement_type,
        speed_counter=speed_counter,
        speed_flag=speed_flag,
        shinespark_timer=shinespark_timer,
        invincibility_timer=0,
        collected_items=collected_items,
        collected_beams=collected_beams,
        max_missiles=max_missiles,
        max_supers=max_supers,
        max_power_bombs=max_power_bombs,
        item_bits_count=item_bits_count,
    )


def _fake_replay_result(
    slug: str,
    category: str = "movement",
    n: int = 90,
    *,
    caption: str = "Continuous wall jump across The Moat gap purely with frame-tight wall kicks.",
    title: str | None = None,
) -> showcase.ReplayResult:
    btns = np.zeros((n, 12), dtype=np.uint8)
    btns[10:40, SNES_RIGHT] = 1
    btns[20:35, SNES_A] = 1
    btns[45:75, SNES_LEFT] = 1
    btns[50:65, SNES_B] = 1
    clip = showcase.ShowcaseClip(
        slug=slug,
        title=title or f"Test Trick {slug.replace('_', ' ').title()}",
        category=category,
        author="tricks-move",
        rom_path="roms/maprando/seed_5/maprando_basic_seed5.sfc",
        resolved_rom_path=Path("/nonexistent/rom.sfc"),
        rom_sha256=None,
        tech_names=("canContinuousWallJump", "canWalljump"),
        room_id=0x95FF,
        room_name="The Moat",
        loadout_summary="No Gravity · No Space Jump · No Speed",
        why_impossible="No Gravity · No Space Jump",
        goal_label="Cross Moat & Exit East Door",
        caption=caption,
        highlight_frame=n // 2,
        goal_frame=n - 20,
        verify_checks={"end_x_min": 400},
        slowmo_window=(20, 40),
        entry_note="synthetic unit test",
        order=None,
        json_path=Path(f"/tmp/{slug}.json"),
        npz_path=Path(f"/tmp/{slug}.npz"),
        entry_state=b"state",
        buttons=btns,
    )
    telem = [
        _make_telemetry(frame=f, x=100 + f * 4, y=200 - (f % 20), vx=3.5, vy=-1.2, pose=0x84, movement_type=0x14)
        for f in range(n)
    ]
    obs = np.zeros((224, 256, 3), dtype=np.uint8)
    obs[:, :, 0] = 30
    obs[60:160, 80:176, 1] = 140
    obs[80:140, 100:156, 2] = 220
    frames = [obs.copy() for _ in range(n)]
    audio = [np.zeros((533, 2), dtype=np.int16) for _ in range(n)]
    return showcase.ReplayResult(
        clip=clip,
        passed=True,
        errors=[],
        warnings=[],
        jargon_warnings=[],
        check_results=[{"check": "end_x_min", "passed": True, "detail": "ok"}],
        opposing_dpad_frames=0,
        rom_sha256_actual="deadbeef",
        audio_rate=31987.0,
        goal_reached_frame=n - 20,
        start_telemetry=telem[0],
        end_telemetry=telem[-1],
        telemetry=telem,
        frames_rgb=frames,
        audio_chunks=audio,
    )


def test_geometry_respects_house_style_quarter_rule() -> None:
    assert showcase.CANVAS_W == 1280
    assert showcase.CANVAS_H == 896
    assert showcase.GAME_W == 256 * 4
    assert showcase.GAME_H == 224 * 4
    assert showcase.SIDE_W / showcase.CANVAS_W <= 0.25


def test_count_opposing_dpad_and_save_rejects_opposing(tmp_path: Path) -> None:
    clean = np.zeros((40, 12), dtype=np.uint8)
    clean[:, SNES_RIGHT] = 1
    assert showcase.count_opposing_dpad(clean) == 0

    bad_lr = clean.copy()
    bad_lr[5, SNES_LEFT] = 1
    assert showcase.count_opposing_dpad(bad_lr) == 1

    bad_ud = clean.copy()
    bad_ud[7, SNES_UP] = 1
    bad_ud[7, SNES_DOWN] = 1
    assert showcase.count_opposing_dpad(bad_ud) == 1

    with pytest.raises(ValueError, match="opposing D-pad"):
        showcase.save_showcase_clip(
            tmp_path,
            slug="bad_clip",
            title="Bad Clip",
            category="movement",
            author="tricks-move",
            rom_path="roms/fake.sfc",
            entry_state=b"rawstate",
            buttons=bad_lr,
            tech_names=["canCWJ"],
            room_id="0x95FF",
            room_name="The Moat",
            loadout_summary="None",
            caption="Invalid clip with opposing directions.",
            highlight_frame=10,
            verify_checks={"end_x_min": 100},
        )


def test_save_and_load_clip_roundtrip_and_v2_fields(tmp_path: Path) -> None:
    btns = np.zeros((48, 12), dtype=np.uint8)
    btns[5:25, SNES_RIGHT] = 1
    btns[10:20, SNES_A] = 1
    raw_state = b"SNES9X_TEST_STATE_PAYLOAD" * 8
    gz_state = gzip.compress(raw_state)

    npz_p, json_p = showcase.save_showcase_clip(
        tmp_path,
        slug="moat_cwj_test",
        title="Moat Continuous Wall Jump",
        category="movement",
        author="tricks-move",
        rom_path="roms/fake.sfc",
        entry_state=gz_state,
        buttons=btns,
        tech_names=["canContinuousWallJump"],
        room_id="0x95FF",
        room_name="The Moat",
        loadout_summary="No Gravity · No Space Jump",
        goal_label="Cross Moat & Exit East Door",
        why_impossible="No Gravity · No Space Jump",
        goal_frame=36,
        caption="Chains frame-tight wall kicks cleanly across the moat to reach the east door.",
        highlight_frame=24,
        verify_checks={"end_x_min": 500, "delta_x_min": 200},
        slowmo_window=(10, 22),
        entry_note="RoomGym entry",
    )
    assert npz_p.is_file() and json_p.is_file()

    loaded = showcase.load_clip(json_p)
    assert loaded.slug == "moat_cwj_test"
    assert loaded.room_id == 0x95FF
    assert loaded.entry_state == raw_state
    assert loaded.num_frames == 48
    assert loaded.slowmo_window == (10, 22)
    assert loaded.highlight_frame == 24
    assert loaded.goal_label == "Cross Moat & Exit East Door"
    assert loaded.why_impossible == "No Gravity · No Space Jump"
    assert loaded.goal_frame == 36
    assert np.array_equal(loaded.buttons, btns)
    assert showcase.lint_plain_english(loaded) == []


def test_lint_plain_english_catches_jargon_and_allows_human_text() -> None:
    clean_res = _fake_replay_result(
        "clean_clip",
        title="Suitless Water Shinespark Escape",
        caption="With 99 HP and no Gravity Suit, Samus charges blue speed underwater and sparks straight through the upper door.",
    )
    assert showcase.lint_plain_english(clean_res.clip) == []

    noisy_res = _fake_replay_result(
        "noisy_clip",
        title="Spike Suit $0A68=1 -> n2",
        caption="Hits f+1 unmorph into pose 0xB9 at r10 c=3 with vy=32 exiting gs=9.",
    )
    warnings = showcase.lint_plain_english(noisy_res.clip)
    joined = " | ".join(warnings)
    for token in ("$0A68", "n2", "f+1", "0xB9", "r10", "c=3", "vy=32", "gs=9"):
        assert token in joined, f"expected jargon linter to flag {token!r}, got: {warnings}"


def test_detect_goal_frame_item_door_and_fallback() -> None:
    res = _fake_replay_result("goal_detect", n=120)
    clip_auto = showcase.ShowcaseClip(**{**res.clip.__dict__, "goal_frame": None})
    start = _make_telemetry(frame=0, room_id=0x95FF, game_state=8, item_bits_count=1)

    # Item collected at frame 70 -> triggers at 70
    trace_item = [
        _make_telemetry(frame=f, room_id=0x95FF, game_state=8, item_bits_count=2 if f >= 70 else 1)
        for f in range(120)
    ]
    assert showcase.detect_goal_frame(clip_auto, start, trace_item) == 70

    # Room exit transition at frame 80 -> triggers at 80
    trace_door = [
        _make_telemetry(frame=f, room_id=0x96BA if f >= 80 else 0x95FF, game_state=11 if f >= 80 else 8, item_bits_count=1)
        for f in range(120)
    ]
    assert showcase.detect_goal_frame(clip_auto, start, trace_door) == 80


def test_evaluate_verify_checks_spatial_item_wram_and_rmode() -> None:
    start = _make_telemetry(frame=0, room_id=0x95FF, x=100, y=400, hp=99, item_bits_count=2)
    mid = _make_telemetry(frame=1, room_id=0x95FF, x=320, y=150, hp=50, item_bits_count=3)
    end = _make_telemetry(frame=2, room_id=0x96BA, x=450, y=180, hp=50, item_bits_count=3)

    w0 = np.zeros(0x20000, dtype=np.uint8)
    w1 = np.zeros(0x20000, dtype=np.uint8)
    w1[ram.ADDR_SHINESPARK_TIMER] = 180
    w2 = np.zeros(0x20000, dtype=np.uint8)
    w2[ram.ADDR_SPEED_FLAG] = 1

    ok, results, errors = showcase.evaluate_verify_checks(
        {
            "end_room_id": "0x96BA",
            "end_room_changed": True,
            "end_x_min": 400,
            "delta_x_min": 300,
            "delta_y_max": -200,
            "peak_y_min": 160,
            "item_collected": True,
            "wram_checks": [
                {"when": "any", "addr": "0x0A68", "size": 2, "op": ">=", "value": 100, "label": "spark_active"},
                {"when": "end", "addr": "0x0B3C", "size": 1, "op": "==", "value": 1, "label": "speed_flag"},
            ],
        },
        start,
        [mid, end],
        wram_start=w0,
        wram_trace=[w1, w2],
    )
    assert ok, f"unexpected errors: {errors}"
    assert all(r["passed"] for r in results)

    rmode_end = _make_telemetry(frame=1, x=200, y=200, hp=0, game_state=8)
    ok_strict, _, errs_strict = showcase.evaluate_verify_checks({"end_x_min": 150}, start, [rmode_end])
    assert not ok_strict
    assert any("end_alive" in e for e in errs_strict)

    ok_rmode, _, errs_rmode = showcase.evaluate_verify_checks(
        {"end_x_min": 150, "allow_zero_hp": True}, start, [rmode_end]
    )
    assert ok_rmode, f"unexpected R-Mode errors: {errs_rmode}"


def test_render_cards_frames_goal_reached_and_contact_sheet_offline(tmp_path: Path) -> None:
    results = [
        _fake_replay_result("moat_cwj", "movement"),
        _fake_replay_result("short_charge_13", "speed"),
        _fake_replay_result("xray_climb", "glitch"),
        _fake_replay_result("kago_clip", "exotic"),
    ]
    intro = showcase.render_intro_card(results)
    assert intro.shape == (showcase.CANVAS_H, showcase.CANVAS_W, 3)

    slate = showcase.render_title_slate(results[0], index=1, total=4, progress=0.6)
    assert slate.shape == (showcase.CANVAS_H, showcase.CANVAS_W, 3)

    frame_before = showcase.render_showcase_frame(results[0], 30, index=1, total=4)
    frame_after = showcase.render_showcase_frame(results[0], 80, index=1, total=4)
    assert frame_before.shape == (showcase.CANVAS_H, showcase.CANVAS_W, 3)
    # Goal banner transforms into emerald GOAL REACHED on frames >= goal_reached_frame
    g0 = frame_before[showcase._GOAL_Y:showcase._GOAL_Y + showcase._GOAL_H, showcase.SIDE_X:]
    g1 = frame_after[showcase._GOAL_Y:showcase._GOAL_Y + showcase._GOAL_H, showcase.SIDE_X:]
    assert float(g1[:, :, 1].mean()) > float(g0[:, :, 1].mean()) + 10.0

    sm_card = showcase.render_slowmo_card(results[0], 20, 40, index=1, total=4)
    assert sm_card.shape == (showcase.CANVAS_H, showcase.CANVAS_W, 3)
    assert float(sm_card[:, showcase.SIDE_X:].std()) > 5.0

    for cf_pose in (0xD3, 0xD4, 0xD7, 0xD8):
        assert showcase.pose_label(cf_pose, 0x00) == "Crystal Flash"
    for xr_pose in (0xD5, 0xD6, 0xD9, 0xDA):
        assert showcase.pose_label(xr_pose, 0x00) == "X-Ray Scope"
    assert showcase.pose_label(0x3D, 0x0F) == "Morph / Unmorph"
    assert showcase.pose_label(0x37, 0x00) == "Morph Ball"
    assert showcase.pose_label(0xB9, 0x00) == "Grapple"
    assert showcase.pose_label(0x01, 0x10) == "Moonwalk"

    outro = showcase.render_outro_card(results)
    assert outro.shape == (showcase.CANVAS_H, showcase.CANVAS_W, 3)

    sheet_path = showcase.render_contact_sheet(results, tmp_path / "contact_sheet.png")
    assert sheet_path.is_file() and sheet_path.stat().st_size > 2000


def test_showcase_has_zero_ram_write_calls() -> None:
    src = Path(showcase.__file__).read_text(encoding="utf-8")
    forbidden = ("write_wram_u8", "write_wram_u16", "memory.assign", "set_value(")
    for token in forbidden:
        assert token not in src, f"forbidden RAM-write token {token!r} found in showcase.py"
    assert "use_restricted_actions=retro.Actions.ALL" in src


@pytest.mark.rom
def test_clean_snes9x_replay_and_mp4_compile_on_real_maprando_rom(tmp_path: Path) -> None:
    rom = showcase.REPO_DIR / "roms" / "maprando" / "seed_5" / "maprando_basic_seed5.sfc"
    state_file = showcase.REPO_DIR / "roms" / "maprando" / "seed_5" / "room2_from_right.state"
    if not rom.is_file() or not state_file.is_file():
        pytest.skip("local maprando seed_5 ROM/state unavailable")

    buttons = np.zeros((60, 12), dtype=np.uint8)
    buttons[5:55, SNES_RIGHT] = 1
    buttons[20:35, SNES_A] = 1

    clips_dir = tmp_path / "clips"
    showcase.save_showcase_clip(
        clips_dir,
        slug="maprando_room_smoke",
        title="Map Rando Clean Replay Smoke",
        category="movement",
        author="tricks-move",
        rom_path=rom,
        entry_state=state_file.read_bytes(),
        buttons=buttons,
        tech_names=["canWalljump"],
        room_id="0xA5ED",
        room_name="Map Rando Smoke Room",
        loadout_summary="Start Loadout · 99 HP",
        goal_label="Cross Smoke Room",
        why_impossible="Start Loadout Only",
        caption="End-to-end clean replay and video render verification.",
        highlight_frame=28,
        verify_checks={"end_room_id": "0xA5ED", "delta_x_min": 30},
        slowmo_window=(20, 32),
        entry_note="seed_5 room2_from_right.state",
    )

    out_mp4 = tmp_path / "smoke.mp4"
    report = showcase.build_showcase(
        clips_dir,
        output_mp4=out_mp4,
        contact_sheet_path=tmp_path / "contact_sheet.png",
        keyframes_dir=tmp_path / "keyframes",
        report_path=tmp_path / "report.json",
        strict_english=True,
        include_intro=True,
        include_slates=True,
        include_outro=True,
    )
    assert report["verified_count"] == 1
    assert report["ram_writes"] == 0
    assert report["opposing_dpad_frames"] == 0
    assert report["jargon_warning_count"] == 0
    assert out_mp4.is_file() and out_mp4.stat().st_size > 10_000
    assert Path(report["contact_sheet_png"]).is_file()
    assert len(report["keyframes"]) == 1 and Path(report["keyframes"][0]).is_file()

    probe = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "stream=codec_type,codec_name,width,height,r_frame_rate,channels",
            "-of", "json",
            str(out_mp4),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    streams = json.loads(probe.stdout)["streams"]
    v_streams = [s for s in streams if s["codec_type"] == "video"]
    a_streams = [s for s in streams if s["codec_type"] == "audio"]
    assert len(v_streams) == 1
    assert v_streams[0]["width"] == 1280
    assert v_streams[0]["height"] == 896
    assert v_streams[0]["codec_name"] == "h264"
    assert v_streams[0]["r_frame_rate"] == "60/1"
    assert len(a_streams) == 1
    assert a_streams[0]["codec_name"] == "aac"
    assert a_streams[0]["channels"] == 2
