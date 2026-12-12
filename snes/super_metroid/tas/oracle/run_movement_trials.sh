#!/usr/bin/env bash
# Drive an unmodified movie or prepared variant with writable state under out.
set -euo pipefail
umask 077
if [[ $# != 2 ]]; then
  echo "usage: $0 OUTPUT_DIRECTORY MOVIE.lsmv" >&2
  exit 2
fi
: "${LSNES_SOURCE:?Set LSNES_SOURCE to the unpacked rr2-beta23 directory}"
: "${WINE:?Set WINE to the Wine executable}"
source_dir="$(realpath "$LSNES_SOURCE")"
movie="$(realpath "$2")"
out="$(realpath -m "$1")"
wrapper="$(realpath "$(dirname "${BASH_SOURCE[0]}")/run_lsnes_100.sh")"
mkdir -p "$out"/{cache,config,data,lsnes,runtime,tmp}
chmod 700 "$out/runtime"
cp -a --reflink=auto "$source_dir"/{lsnes-bsnes.exe,data} "$out/lsnes/"
export XDG_RUNTIME_DIR="$out/runtime" TMPDIR="$out/tmp"
export XDG_CACHE_HOME="$out/cache" XDG_CONFIG_HOME="$out/config" XDG_DATA_HOME="$out/data"
unset WAYLAND_DISPLAY WAYLAND_SOCKET
export XDG_SESSION_TYPE=x11
export WINEPREFIX="$out/wine" LSNES="$out/lsnes/lsnes-bsnes.exe" MOVIE="$movie"
if [[ ! -d "$WINEPREFIX/drive_c" && -n "${WINE_TEMPLATE:-}" ]]; then
  cp -a --reflink=auto "$WINE_TEMPLATE" "$WINEPREFIX"
fi
cd "$out"
rm -f complete proof.json
: >display
Xvfb -displayfd 3 -screen 0 800x600x24 -nolisten tcp 3>display >xvfb.log 2>&1 &
xvfb_pid=$!
trap 'kill "$xvfb_pid" 2>/dev/null || true; wait "$xvfb_pid" 2>/dev/null || true' EXIT
for n in {1..100}; do
  [[ -s display ]] && break
  kill -0 "$xvfb_pid"
  sleep .1
done
[[ -s display ]]
export DISPLAY=":$(cat display)"
export SERIES_START="${SERIES_START:-21650}" MAX_FRAMES="${MAX_FRAMES:-23010}"
export SERIES_STRIDE=1 EARLY_EXIT=0 MOVEMENT_ROOM="${MOVEMENT_ROOM:-0x96ba}"
"$wrapper" "$out" >launch.log 2>&1
[[ -s proof.json ]]
touch complete
