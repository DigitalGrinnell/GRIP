#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT="$SCRIPT_DIR/GitHub-Local-Apps-Poster.html"

case "$#" in
  0)
    MODE="poster"
    ;;
  1)
    if [[ "$1" != "desktop" ]]; then
      printf 'Usage: %s [desktop]\n' "${0##*/}" >&2
      exit 2
    fi
    MODE="desktop"
    ;;
  *)
    printf 'Usage: %s [desktop]\n' "${0##*/}" >&2
    exit 2
    ;;
esac

python3 "$SCRIPT_DIR/generate-github-local-apps-poster.py" \
  --scan-dir "$HOME/GitHub" \
  --inventory "" \
  --output "$OUTPUT"

if [[ "$MODE" == "desktop" ]]; then
  python3 "$SCRIPT_DIR/display-poster-side-by-side.py" "$OUTPUT"
else
  open "$OUTPUT"
fi
