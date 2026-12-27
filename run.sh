#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT="$SCRIPT_DIR/GitHub-Local-Apps-Poster.html"

MODE="${1:-poster}"
if [[ "$#" -gt 1 || ( "$#" -eq 1 && "$1" != "desktop" && "$1" != "inventory" ) ]]; then
  printf 'Usage: %s [desktop|inventory]\n' "${0##*/}" >&2
  exit 2
fi

python3 "$SCRIPT_DIR/generate_product_inventory.py"
if [[ "$MODE" == "inventory" ]]; then
  exit 0
fi

python3 "$SCRIPT_DIR/generate-github-local-apps-poster.py" \
  --scan-dir "$HOME/GitHub" \
  --inventory "" \
  --output "$OUTPUT"

if [[ "$MODE" == "desktop" ]]; then
  python3 "$SCRIPT_DIR/display-poster-side-by-side.py" "$OUTPUT"
else
  open "$OUTPUT"
fi
