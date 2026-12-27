"""Read GRIP's version from its single source of truth."""

from pathlib import Path


def get_version() -> str:
    path = Path(__file__).resolve().with_name("VERSION.md")
    version = path.read_text(encoding="utf-8").strip()
    if not version:
        raise ValueError(f"GRIP version file is empty: {path}")
    return version
