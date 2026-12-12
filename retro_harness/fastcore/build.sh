#!/usr/bin/env bash
# Build snes9x_fast_libretro.so for search workers.
#
# Same snes9x source as the stable-retro wheel in the venv (pinned below), plus
# fastsnes.cpp, compiled for this CPU. With --pgo it trains on the states given
# and rebuilds with the profile. Check the result with
# `python -m retro_harness.fastcore verify` before trusting it.
#
#   retro_harness/fastcore/build.sh                     # -O3 -march=native, LTO (incremental, .d deps)
#   retro_harness/fastcore/build.sh --pgo ROM STATE...  # plus profile-guided, trained on STATEs
#   retro_harness/fastcore/build.sh --ubsan             # UBSan build at build/fastcore/snes9x_fast_ubsan.so
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
REV=cd7f8af3861e346060f76e65d462c8f5ab2342eb # stable-retro v0.9.8: snes9x 1.54.1 as shipped in the wheel
BUILD=$ROOT/build/fastcore # outside the package: the clone carries Python files of its own
SRC=$BUILD/stable-retro
OUT=$HERE/snes9x_fast_libretro.so
CXX=${CXX:-g++}
JOBS=${JOBS:-$(nproc 2>/dev/null || echo 16)}

MODE=normal
TRAIN=()
if [ "${1:-}" = "--pgo" ]; then
  MODE=pgo
  shift
  TRAIN=("$@")
  [ ${#TRAIN[@]} -gt 1 ] || { echo "--pgo needs the ROM and save states to train on" >&2; exit 2; }
elif [ "${1:-}" = "--ubsan" ]; then
  MODE=ubsan
  OUT=$BUILD/snes9x_fast_ubsan.so
fi

if [ ! -d "$SRC/cores/snes" ]; then
  mkdir -p "$BUILD"
  git clone --quiet --filter=blob:none --no-checkout https://github.com/Farama-Foundation/stable-retro.git "$SRC"
  git -C "$SRC" sparse-checkout set cores/snes
  git -C "$SRC" checkout --quiet "$REV"
fi
[ "$(git -C "$SRC" rev-parse HEAD)" = "$REV" ] || { echo "$SRC is not at $REV" >&2; exit 2; }

# Only re-apply idle_loop.patch when the patch file changed, preserving mtimes
# of untouched snes9x sources so incremental rebuilds stay near-instant.
PATCH_HASH=$(sha256sum "$HERE/idle_loop.patch" | awk '{print $1}')
STAMP=$BUILD/.patch.sha256
if [ ! -f "$STAMP" ] || [ "$(cat "$STAMP")" != "$PATCH_HASH" ]; then
  # Only revert files that are currently modified instead of touching all 42 sources.
  CHANGED=$(git -C "$SRC" diff --name-only -- cores/snes)
  if [ -n "$CHANGED" ]; then
    printf '%s\n' "$CHANGED" | xargs -r git -C "$SRC" checkout --quiet --
  fi
  git -C "$SRC" apply "$HERE/idle_loop.patch"
  printf '%s\n' "$PATCH_HASH" > "$STAMP"
fi

CORE=$SRC/cores/snes
SOURCES=(
  apu/apu.cpp apu/bapu/dsp/sdsp.cpp apu/bapu/dsp/SPC_DSP.cpp apu/bapu/smp/smp.cpp apu/bapu/smp/smp_state.cpp
  bsx.cpp c4.cpp c4emu.cpp cheats.cpp cheats2.cpp clip.cpp conffile.cpp controls.cpp cpu.cpp cpuexec.cpp
  cpuops.cpp crosshairs.cpp dma.cpp dsp.cpp dsp1.cpp dsp2.cpp dsp3.cpp dsp4.cpp fxinst.cpp fxemu.cpp gfx.cpp
  globals.cpp logger.cpp memmap.cpp obc1.cpp msu1.cpp ppu.cpp stream.cpp sa1.cpp sa1cpu.cpp sdd1.cpp
  sdd1emu.cpp seta.cpp seta010.cpp seta011.cpp seta018.cpp snapshot.cpp snes9x.cpp spc7110.cpp srtc.cpp
  tile.cpp libretro/libretro.cpp
)
# The stock defines from the core's Makefile (LAGFIX is on in the wheel build).
DEFS=(-DLAGFIX -DNDEBUG -DRIGHTSHIFT_IS_SAR -D__LIBRETRO__ -DHAVE_STRINGS_H)
INC=(-I"$CORE/libretro" -I"$CORE" -I"$CORE/apu" -I"$CORE/apu/bapu")
# No fast-math and no FMA contraction: emulation must stay bit-exact.
IS_CLANG=0
if "$CXX" --version 2>/dev/null | grep -qi clang; then
  IS_CLANG=1
  LTO_FLAG=-flto=thin
  LD_FLAGS=()
  if command -v ld.lld >/dev/null 2>&1; then
    LD_FLAGS=(-fuse-ld=lld)
  fi
else
  LTO_FLAG=-flto=auto
  LD_FLAGS=()
fi
OPT=(-O3 -march=native "$LTO_FLAG" -fno-plt -fno-semantic-interposition -ffp-contract=off -fomit-frame-pointer)
if [ "$MODE" = ubsan ]; then
  OPT=(-O2 -g -march=native -fno-omit-frame-pointer -ffp-contract=off -fsanitize=undefined -fno-sanitize-recover=alignment)
fi
BASE=(-fPIC -fno-rtti -fno-exceptions -w)

compile() { # $1 = object dir, $2 = incremental (0|1), $3 = target .so, rest = extra flags
  local obj=$1 inc=$2 target=$3
  shift 3
  mkdir -p "$obj"
  local fkey="$CXX|${DEFS[*]}|${OPT[*]}|${BASE[*]}|$*"
  if [ "$inc" = 0 ] || [ ! -f "$obj/.flags" ] || [ "$(cat "$obj/.flags")" != "$fkey" ]; then
    rm -f "$obj"/*.o "$obj"/*.d
    printf '%s\n' "$fkey" > "$obj/.flags"
  fi
  local to_build=()
  if [ "$inc" = 0 ]; then
    to_build=("${SOURCES[@]}" fastsnes)
  else
    mapfile -t to_build < <("${PYTHON:-python3}" - "$HERE" "$CORE" "$obj" "${SOURCES[@]}" fastsnes <<'PY'
import os, sys

here, core, obj_dir = sys.argv[1], sys.argv[2], sys.argv[3]
sources = sys.argv[4:]

def deps_from_d(d_path: str) -> list[str] | None:
    try:
        text = open(d_path, "r", encoding="utf-8").read()
    except OSError:
        return None
    text = text.replace("\\\n", " ")
    for line in text.splitlines():
        if ":" in line:
            _, rhs = line.split(":", 1)
            return [tok for tok in rhs.split() if tok]
    return None

for src in sources:
    src_path = os.path.join(here, "fastsnes.cpp") if src == "fastsnes" else os.path.join(core, src)
    stem = src.replace("/", "_")
    o_path = os.path.join(obj_dir, f"{stem}.o")
    d_path = os.path.join(obj_dir, f"{stem}.d")
    if not os.path.exists(o_path):
        print(src)
        continue
    o_mtime = os.path.getmtime(o_path)
    if os.path.getmtime(src_path) > o_mtime:
        print(src)
        continue
    deps = deps_from_d(d_path)
    if deps is None:
        print(src)
        continue
    if any((not os.path.exists(p)) or os.path.getmtime(p) > o_mtime for p in deps):
        print(src)
PY
    )
  fi
  if [ ${#to_build[@]} -gt 0 ]; then
    printf '%s\n' "${to_build[@]}" | xargs -P "$JOBS" -I{} bash -c '
      src={}; [ "$src" = fastsnes ] && in='"$HERE"'/fastsnes.cpp || in='"$CORE"'/$src
      stem=$(echo "$src" | tr / _)
      o='"$obj"'/"$stem".o
      d='"$obj"'/"$stem".d
      exec '"$CXX"' '"${INC[*]} ${DEFS[*]} ${OPT[*]} ${BASE[*]}"' '"$*"' -MMD -MP -MF "$d" -c "$in" -o "$o"'
  fi
  local link_tmp="${target}.tmp.$$"
  trap 'rm -f "$link_tmp"' ERR
  "$CXX" -shared -fPIC "${OPT[@]}" "${LD_FLAGS[@]}" "$@" -Wl,-Bsymbolic -Wl,--version-script="$HERE/link.T" -o "$link_tmp" "$obj"/*.o -lm
  mv "$link_tmp" "$target"
  trap - ERR
}

if [ "$MODE" = pgo ]; then
  PROF=$BUILD/pgo
  TRAIN_SO=$BUILD/snes9x_fast_train.so
  rm -rf "$PROF" "$TRAIN_SO" && mkdir -p "$PROF"
  if [ $IS_CLANG = 1 ]; then
    compile "$BUILD/obj-pgo" 0 "$TRAIN_SO" -fprofile-instr-generate="$PROF/default_%p.profraw"
    PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" FASTCORE_LIB="$TRAIN_SO" \
      "${PYTHON:-python}" -m retro_harness.fastcore train --rom "${TRAIN[0]}" --idle-loop "${IDLE_LOOP:-0}" "${TRAIN[@]:1}"
    llvm-profdata merge -output="$PROF/merged.profdata" "$PROF"/*.profraw
    compile "$BUILD/obj-pgo" 0 "$OUT" -fprofile-instr-use="$PROF/merged.profdata"
  else
    # One object dir for both passes: the profile files are named after the objects.
    # Pass 1 compiles into a separate training binary without LTO so $OUT stays untouched until Pass 2 succeeds.
    compile "$BUILD/obj-pgo" 0 "$TRAIN_SO" -fno-lto -fprofile-generate -fprofile-dir="$PROF"
    PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" FASTCORE_LIB="$TRAIN_SO" \
      "${PYTHON:-python}" -m retro_harness.fastcore train --rom "${TRAIN[0]}" --idle-loop "${IDLE_LOOP:-0}" "${TRAIN[@]:1}"
    compile "$BUILD/obj-pgo" 0 "$OUT" -fprofile-use -fprofile-dir="$PROF" -fprofile-partial-training -Wno-missing-profile
  fi
  rm -f "$TRAIN_SO"
elif [ "$MODE" = ubsan ]; then
  compile "$BUILD/obj-ubsan" 1 "$OUT"
else
  compile "$BUILD/obj" 1 "$OUT"
fi
echo "built $OUT"
