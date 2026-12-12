#!/bin/bash
# Set up the Super Metroid environment (uv venv + import paths).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"

echo "Setting up super_metroid environment..."

if [[ ! -d "$VENV_DIR" ]]; then
    echo "Creating virtual environment..."
    uv venv "$VENV_DIR"
fi

echo "Installing dependencies..."
uv sync --all-extras   # ml (opencv, torch) is used by scripts/tools/yt_ref_lib.py, generalist/, rooms/

# The package lives at snes/super_metroid/ but imports as `super_metroid`.
# A site .pth puts the repo root and snes/ on sys.path for `uv run python ...`.
if [[ ! -f "$SCRIPT_DIR/.env" && -f "$SCRIPT_DIR/.env.example" ]]; then
    cp "$SCRIPT_DIR/.env.example" "$SCRIPT_DIR/.env"
    echo "Created .env from .env.example."
fi
SITE_PACKAGES="$(
    uv run python -c "import site; print(site.getsitepackages()[0])"
)"
cat > "$SITE_PACKAGES/super_metroid_paths.pth" <<EOF
$SCRIPT_DIR
$SCRIPT_DIR/snes
EOF
echo "Installed $SITE_PACKAGES/super_metroid_paths.pth"

for rom in SuperMetroid.sfc SuperMetroid_Practice.sfc; do
    if [[ ! -f "$SCRIPT_DIR/roms/$rom" ]]; then
        echo "warning: roms/$rom missing (gitignored; supply your own copy, see README.md)" >&2
    fi
done

echo ""
echo "Setup complete. Try:"
echo "  uv run python -m super_metroid.splice policy list"
