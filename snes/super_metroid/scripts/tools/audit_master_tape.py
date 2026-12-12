"""Independent audit of the Clean master tape: raw buttons from power-on.

Deliberately imports nothing from ``super_metroid.splice``, ``assist``,
``combat`` or ``routes``. It boots the tape's recorded emulator from power-on,
feeds each 12-button row of ``master_tape_clean.npz`` to ``env.step`` once, and
never calls set_state/set_ram/assign. It then compares the end state with the
build-time report. If the tape reaches the recorded state this way, no state
load, RAM write, assist or harness code can have contributed.

    uv run python snes/super_metroid/scripts/tools/audit_master_tape.py
    uv run python snes/super_metroid/scripts/tools/audit_master_tape.py --headed
    uv run python snes/super_metroid/scripts/tools/audit_master_tape.py --headed --from-frame 220000

``--headed`` opens the shared viewer at real time; use [ and ] to change speed.
Skipped frames before ``--from-frame`` still run, unrendered and unthrottled.

``--video OUT.mp4`` encodes the same replay (with audio and a frame/clock/
button footer) while it audits, so the watchable file and the PASS come from
one power-on run. The encoder is the shared ``retro_harness.video`` writer; it
only reads frames and never touches the core.

    uv run python snes/super_metroid/scripts/tools/audit_master_tape.py \\
        --stem speed_benchmarks/v9_ridley_to_credits_sol/v9_ridley_credits_clean \\
        --video snes/super_metroid/recordings/v9_full_run.mp4
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

from super_metroid.dev.common import (
    BACKEND_ENV,
    available_backends,
    endpoint_digest,
    make_dev_env,
    supports_video,
    tape_backend,
)

GAME = "SuperMetroid-Snes"
GAME_DIR = Path(__file__).resolve().parents[2]
REC = GAME_DIR / "recordings"
VANILLA_SHA1 = "da957f0d63d14cb441d215462904c4fa8519c613"


def word(ram: np.ndarray, addr: int) -> int:
    return int(ram[addr]) | int(ram[addr + 1]) << 8


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stem", default="master_tape_clean")
    ap.add_argument("--backend", choices=available_backends())
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--from-frame", type=int, default=0)
    ap.add_argument("--max-frames", type=int, default=0)
    ap.add_argument("--video", type=Path, default=None, help="write an MP4 of the replay from --from-frame")
    ap.add_argument("--video-layout", choices=("native", "youtube"), default="native")
    ap.add_argument(
        "--native-fps",
        action="store_true",
        help="encode MP4 at the core's native screen rate with unmodified audio (no 60↔60.1 Hz rescaling)",
    )
    ap.add_argument(
        "--export-movie",
        type=Path,
        default=None,
        help="after PASS, export the verified tape as a TASVideos movie (.bk2, .lsmv, or .smv)",
    )
    ap.add_argument("--export-author", default="retro_harness", help="Author header for --export-movie")
    args = ap.parse_args()

    from os import environ

    if args.backend:
        environ[BACKEND_ENV] = args.backend
    stem = Path(args.stem)
    if not stem.with_suffix(".json").is_file():
        stem = REC / stem
    report = json.loads(stem.with_suffix(".json").read_text())
    tape = np.load(stem.with_suffix(".npz"))["actions"]
    assert tape.ndim == 2 and tape.shape[1] == 12 and np.isin(tape, [0, 1]).all()
    assert hashlib.sha256(tape.tobytes()).hexdigest() == report["tape_sha256"], "tape digest"

    backend = tape_backend(report)
    if not supports_video(backend) and (args.headed or args.video):
        ap.error(f"{backend} tape audit supports headless WRAM verification; video/headed requires a video-capable core")
    rom = (GAME_DIR / "custom_integrations" / GAME / "rom.sfc").resolve()
    sha1 = hashlib.sha1(rom.read_bytes()).hexdigest()
    print(f"rom {rom} sha1 {sha1} vanilla={sha1 == VANILLA_SHA1}")

    env = make_dev_env(backend=backend)
    try:
        env.reset()
        return audit(env, args, report, tape, sha1)
    finally:
        env.close()


def audit(env, args, report: dict, tape: np.ndarray, sha1: str) -> int:
    frames = len(tape) if not args.max_frames else min(args.max_frames, len(tape))
    tail_frames = int(report.get("credits_tail_frames", 0))
    row_end = len(tape) - tail_frames
    deaths = 0
    leave_got: tuple[int, int, int, int] | None = None
    writer = None
    if args.video is not None:
        from retro_harness.video import FrameVideoWriter, VideoCaptureConfig

        cfg = VideoCaptureConfig.youtube() if args.video_layout == "youtube" else VideoCaptureConfig(scale=3, preset="veryfast")
        h, w = env.observation_space.shape[:2]
        if args.native_fps:
            fps = env.em.get_screen_rate()
            audio_rate = env.em.get_audio_rate()
        else:
            # 60 fps clock mode: scale audio by the same ratio so it stays in sync.
            fps = cfg.fps
            audio_rate = env.em.get_audio_rate() * float(cfg.fps) / env.em.get_screen_rate()
        writer = FrameVideoWriter(
            args.video, width=w, height=h, fps=fps, scale=cfg.scale, crf=cfg.crf,
            preset=cfg.preset, audio_rate=audio_rate, footer=cfg.footer, layout=cfg.layout,
        )
    for i in range(frames):
        if args.headed and i == args.from_frame:
            from retro_harness.headed import attach_headed
            attach_headed(env, title="Super Metroid tape replay", speed=1.0)
        obs = env.step(tape[i])[0]
        if writer is not None and i >= args.from_frame:
            writer.write(obs, audio=env.em.get_audio(), action=tape[i], frame_index=i)
        if i + 1 == row_end:
            ram = env.get_ram()
            leave_got = (word(ram, 0x79B), word(ram, 0xAF6), word(ram, 0xAFA), word(ram, 0x9C2))
        if i % 30 == 0:
            ram = env.get_ram()
            gs = word(ram, 0x0998)
            if 0x13 <= gs <= 0x1A:
                deaths += 1
        if i % 20000 == 0:
            ram = env.get_ram()
            print(f"frame {i:>7} room 0x{word(ram, 0x79B):04X} "
                  f"({word(ram, 0xAF6)},{word(ram, 0xAFA)}) energy {word(ram, 0x9C2)}", flush=True)
    if writer is not None:
        print(f"video {writer.close()} ({writer.frames} frames)", flush=True)

    ram = env.get_ram()
    got = {
        "room": word(ram, 0x79B), "x": word(ram, 0xAF6), "y": word(ram, 0xAFA),
        "energy": word(ram, 0x9C2), "max_energy": word(ram, 0x9C4),
        "missiles": word(ram, 0x9C6), "max_missiles": word(ram, 0x9C8),
        "supers": word(ram, 0x9CA), "max_supers": word(ram, 0x9CC),
        "pbs": word(ram, 0x9CE), "max_pbs": word(ram, 0x9D0),
        "items": word(ram, 0x9A4), "beams": word(ram, 0x9A8),
        "game_state": word(ram, 0x998),
    }
    print("final", {k: (hex(v) if k in ("room", "items", "beams") else v) for k, v in got.items()})
    ok = sha1 == VANILLA_SHA1 and deaths == 0
    if not (sha1 == VANILLA_SHA1):
        print(f"FAIL: non-vanilla ROM sha1 {sha1} != {VANILLA_SHA1}")
    if deaths:
        print(f"FAIL: observed {deaths} death-state samples")
    if frames == len(tape):
        endpoint = endpoint_digest(env)
        same = endpoint == report["endpoint_sha256"]
        print(f"emulator snapshot sha256 matches build report: {same}")
        print(f"  audit {endpoint}\n  report {report['endpoint_sha256']}")
        ok &= same
        last = report["rows"][-1]
        want_room = int(last["room"], 16) if not last.get("to_room") else int(last["to_room"], 16)
        want = (want_room, last["leave_x"], last["leave_y"], last["energy"])
        print(f"report leave at frame {row_end} (room, x, y, energy):", tuple(hex(want[0]) if i == 0 else v for i, v in enumerate(want)))
        if leave_got != want:
            print(f"FAIL: leave mismatch at frame {row_end}: got {leave_got} != want {want}")
            ok = False
        if report.get("credits_complete"):
            final_credits = (
                word(ram, 0x998) == 39
                and word(ram, 0x1F51) == 0xE7BA
                and word(ram, 0x1997) == 0xFFB0
                and not any(ram[0x19CD:0x19D5])
            )
            print(f"final credits screen verified in WRAM: {final_credits}")
            ok &= final_credits
        fs = report.get("final_state") or {}
        if fs:
            field_pairs = [
                ("room", "room_id"), ("x", "samus_x"), ("y", "samus_y"),
                ("energy", "health"), ("max_energy", "max_health"),
                ("missiles", "missiles"), ("max_missiles", "max_missiles"),
                ("supers", "super_missiles"), ("max_supers", "max_super_missiles"),
                ("pbs", "power_bombs"), ("max_pbs", "max_power_bombs"),
                ("items", "collected_items"), ("beams", "collected_beams"),
                ("game_state", "game_state"),
            ]
            mismatches = {k: (got[k], fs[fk]) for k, fk in field_pairs if fk in fs and got[k] != fs[fk]}
            if mismatches:
                print(f"FAIL: final_state mismatches: {mismatches}")
                ok = False
        ok &= got["energy"] > 0
    if frames != len(tape):
        print(f"frames {frames}  PARTIAL RUN: nothing compared (full tape is {len(tape)} frames)")
        return 0
    print(f"frames {frames}  RESULT {'PASS' if ok else 'MISMATCH'}")
    if args.export_movie is not None:
        if not ok:
            print("skipping --export-movie because audit did not PASS")
        else:
            from retro_harness.tas_export import MovieExportMetadata, export_movie

            backend = tape_backend(report)
            meta = MovieExportMetadata(
                author=args.export_author,
                rom_sha1=sha1,
                rom_sha256=report.get("rom_sha256"),
                rerecord_count=int(report.get("rollout_restores") or 0),
                backend=backend,
                comments=[
                    f"AuditedStem: {args.stem}",
                    f"AuthoringBackend: {backend}",
                    f"TapeSHA256: {report.get('tape_sha256', '')}",
                    f"EndpointSHA256: {report.get('endpoint_sha256', '')}",
                    "AuditResult: PASS",
                ],
            )
            out = export_movie(tape.tolist(), args.export_movie, meta=meta)
            print(f"exported TASVideos movie: {out} ({frames} frames, {out.stat().st_size} B)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
