#!/usr/bin/env bash
# Build snes9x_fast_libretro.so for search workers.
#
# Same snes9x source as the stable-retro wheel in the venv (pinned below), plus
# fastsnes.cpp, compiled for this CPU. With --pgo it trains on the states given
# and rebuilds with the profile. Check the result with
# `python -m retro_harness.fastcore verify` before trusting it.
#
#   retro_harness/fastcore/build.sh            # -O3 -march=native, LTO
#   retro_harness/fastcore/build.sh --pgo ROM STATE...  # plus profile-guided, trained on STATEs
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
REV=cd7f8af3861e346060f76e65d462c8f5ab2342eb # stable-retro v0.9.8: snes9x 1.54.1 as shipped in the wheel
BUILD=$ROOT/build/fastcore # outside the package: the clone carries Python files of its own
SRC=$BUILD/stable-retro
OUT=$HERE/snes9x_fast_libretro.so
CXX=${CXX:-g++}
JOBS=${JOBS:-16}

PGO=0
TRAIN=()
if [ "${1:-}" = "--pgo" ]; then
  PGO=1
  shift
  TRAIN=("$@")
  [ ${#TRAIN[@]} -gt 1 ] || { echo "--pgo needs the ROM and save states to train on" >&2; exit 2; }
fi

if [ ! -d "$SRC/cores/snes" ]; then
  mkdir -p "$BUILD"
  git clone --quiet --filter=blob:none --no-checkout https://github.com/Farama-Foundation/stable-retro.git "$SRC"
  git -C "$SRC" sparse-checkout set cores/snes
  git -C "$SRC" checkout --quiet "$REV"
fi
[ "$(git -C "$SRC" rev-parse HEAD)" = "$REV" ] || { echo "$SRC is not at $REV" >&2; exit 2; }

# The wait-loop hook (idle_loop.patch) is the only change to snes9x itself.
git -C "$SRC" checkout --quiet -- cores/snes
git -C "$SRC" apply "$HERE/idle_loop.patch"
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
OPT=(-O3 -march=native -flto=auto -fno-plt -fno-semantic-interposition -ffp-contract=off -fomit-frame-pointer)
BASE=(-fPIC -fno-rtti -fno-exceptions -w)

compile() { # $1 = object dir, rest = extra flags
  local obj=$1
  shift
  mkdir -p "$obj"
  printf '%s\n' "${SOURCES[@]}" fastsnes | xargs -P "$JOBS" -I{} bash -c '
    src={}; [ "$src" = fastsnes ] && in='"$HERE"'/fastsnes.cpp || in='"$CORE"'/$src
    o='"$obj"'/$(echo "$src" | tr / _).o
    exec '"$CXX"' '"${INC[*]} ${DEFS[*]} ${OPT[*]} ${BASE[*]}"' '"$*"' -c "$in" -o "$o"'
  "$CXX" -shared -fPIC "${OPT[@]}" "$@" -Wl,-Bsymbolic -Wl,--version-script="$HERE/link.T" -o "$OUT.tmp" "$obj"/*.o -lm
  mv "$OUT.tmp" "$OUT"
}

if [ $PGO = 1 ]; then
  PROF=$BUILD/pgo
  rm -rf "$PROF" && mkdir -p "$PROF"
  # One object dir for both passes: the profile files are named after the objects.
  compile "$BUILD/obj-pgo" -fprofile-generate -fprofile-dir="$PROF"
  PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" FASTCORE_LIB="$OUT" \
    "${PYTHON:-python}" -m retro_harness.fastcore train --rom "${TRAIN[0]}" --idle-loop "${IDLE_LOOP:-0}" "${TRAIN[@]:1}"
  compile "$BUILD/obj-pgo" -fprofile-use -fprofile-dir="$PROF" -fprofile-partial-training -Wno-missing-profile
else
  compile "$BUILD/obj"
fi
echo "built $OUT"
