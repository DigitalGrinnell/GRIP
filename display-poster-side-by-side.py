#!/usr/bin/env python3
"""Create a side-by-side browser view and macOS Desktop shortcut for a poster."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from grip_version import get_version


VIEWER_STYLE = """
  html, body { height: 100%; overflow: hidden; }
  body { display: flex; flex-direction: column; }
  #toolbar { position: static; flex: 0 0 auto; }
  #toolbar .hint { display: none; }
  .screen-only { display: none !important; }
  #sheets {
    display: flex;
    flex: 1 1 auto;
    min-width: 0;
    min-height: 0;
    align-items: center;
    justify-content: center;
    gap: 12px;
    overflow: auto;
    padding: 12px;
  }
  #sheets > .sheet { flex: 0 0 auto; margin: 0; }
"""

VIEWER_SCRIPT = """
<script>
(() => {
  const sheets = document.getElementById("sheets");
  const fitPages = () => {
    const pages = [...sheets.children];
    if (!pages.length) return;
    const style = getComputedStyle(pages[0]);
    const pageWidth = parseFloat(style.width);
    const pageHeight = parseFloat(style.height);
    const gap = parseFloat(getComputedStyle(sheets).columnGap) || 12;
    const scale = Math.max(0.05, Math.min(
      (sheets.clientWidth - 24 - gap * (pages.length - 1)) /
        (pageWidth * pages.length),
      (sheets.clientHeight - 24) / pageHeight
    ));
    pages.forEach(page => { page.style.zoom = String(scale); });
  };
  new ResizeObserver(fitPages).observe(sheets);
  new MutationObserver(fitPages).observe(sheets, { childList: true });
  window.addEventListener("resize", fitPages);
  fitPages();
})();
</script>
"""


def create_viewer(poster_path: Path, viewer_path: Path) -> Path:
    """Write a copy of the poster with a responsive side-by-side screen layout."""
    html = poster_path.read_text(encoding="utf-8")
    if "</style>" not in html or "</body>" not in html:
        raise ValueError(f"Not a supported poster HTML file: {poster_path}")

    html = html.replace("</style>", VIEWER_STYLE + "</style>", 1)
    html = html.replace("</body>", VIEWER_SCRIPT + "\n</body>", 1)
    viewer_path.write_text(html, encoding="utf-8")
    return viewer_path


def create_shortcut(viewer_path: Path, shortcut_path: Path) -> Path:
    """Create a Desktop symlink that opens the viewer HTML file."""
    resolved_viewer = viewer_path.resolve()
    if shortcut_path.is_symlink() and shortcut_path.resolve() == resolved_viewer:
        return shortcut_path
    if shortcut_path.exists() or shortcut_path.is_symlink():
        raise FileExistsError(f"refusing to replace existing Desktop item: {shortcut_path}")
    shortcut_path.symlink_to(resolved_viewer)
    return shortcut_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create a side-by-side desktop view of a generated poster."
    )
    parser.add_argument("--version", action="version", version=f"GRIP v{get_version()}")
    parser.add_argument(
        "poster",
        nargs="?",
        type=Path,
        default=Path(__file__).resolve().with_name("GitHub-Local-Apps-Poster.html"),
        help="Generated poster HTML (default: GitHub-Local-Apps-Poster.html)",
    )
    args = parser.parse_args()

    poster_path = args.poster.expanduser().resolve()
    if not poster_path.is_file():
        parser.error(f"poster not found: {poster_path}; generate it with ./run.sh first")

    desktop = Path.home() / "Desktop"
    if not desktop.is_dir():
        parser.error(f"Desktop folder not found: {desktop}")

    viewer_path = poster_path.with_name(f"{poster_path.stem}-Side-by-Side.html")
    shortcut_path = desktop / "GRIP-Poster-Reference.html"
    try:
        create_viewer(poster_path, viewer_path)
        create_shortcut(viewer_path, shortcut_path)
        subprocess.run(["open", str(viewer_path)], check=True)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"ERROR: could not create or open poster reference: {error}", file=sys.stderr)
        return 1

    print(f"Created viewer: {viewer_path}")
    print(f"Created Desktop shortcut: {shortcut_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
