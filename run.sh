#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT="$SCRIPT_DIR/GitHub-Local-Apps-Poster.html"

MODE="${1:-gui}"
if [[ "$#" -eq 1 && "$1" == "--version" ]]; then
  python3 "$SCRIPT_DIR/generate-github-local-apps-poster.py" --version
  exit 0
fi
if [[ "$#" -gt 1 || ( "$#" -eq 1 && "$1" != "gui" && "$1" != "poster" && "$1" != "desktop" && "$1" != "inventory" ) ]]; then
  printf 'Usage: %s [gui|poster|desktop|inventory|--version]\n' "${0##*/}" >&2
  exit 2
fi

if [[ "$MODE" == "gui" ]]; then
  if [[ -d "$SCRIPT_DIR/dist/GRIP.app" ]]; then
    exec open -n -W "$SCRIPT_DIR/dist/GRIP.app"
  fi
  if [[ ! -x "$SCRIPT_DIR/.venv/bin/python" ]]; then
    printf 'GUI dependencies missing. Run: python3 -m venv .venv && .venv/bin/python -m pip install -r requirements-gui.txt\n' >&2
    exit 1
  fi
  exec "$SCRIPT_DIR/.venv/bin/python" "$SCRIPT_DIR/grip_gui.py"
fi

python3 "$SCRIPT_DIR/generate_product_inventory.py"
if [[ "$MODE" == "inventory" ]]; then
  exit 0
fi

python3 "$SCRIPT_DIR/generate-github-local-apps-poster.py" \
  --inventory "$SCRIPT_DIR/GitHub-Product-Inventory.md" \
  --output "$OUTPUT"

if [[ "$MODE" == "desktop" ]]; then
  python3 "$SCRIPT_DIR/display-poster-side-by-side.py" "$OUTPUT"
else
  open "$OUTPUT"
fi
