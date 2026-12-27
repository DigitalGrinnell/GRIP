#!/usr/bin/env python3
"""Build a self-contained macOS GRIP app without modifying the shared Flet viewer."""

from __future__ import annotations

import plistlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import flet_desktop
from flet.utils import safe_tar_extractall

from grip_version import get_version


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "dist" / "GRIP.app"


def main() -> None:
    if sys.platform != "darwin":
        raise SystemExit("The macOS app must be built on macOS.")
    if OUTPUT.exists() or OUTPUT.is_symlink():
        raise SystemExit(f"Refusing to overwrite existing app: {OUTPUT}")
    cli = Path(sys.executable).parent / "flet"
    if not cli.is_file():
        raise SystemExit("Install build dependencies from requirements-macos-build.txt first.")
    source = Path(flet_desktop.get_package_bin_dir()) / "flet-macos.tar.gz"
    icon = ROOT / "assets" / "grip-icon.icns"
    with tempfile.TemporaryDirectory(prefix="grip-build-") as directory:
        work = Path(directory)
        with tarfile.open(source, "r:gz") as archive:
            safe_tar_extractall(archive, str(work))
        viewer = work / "Flet.app"
        shutil.copyfile(icon, viewer / "Contents" / "Resources" / "AppIcon.icns")
        plist = viewer / "Contents" / "Info.plist"
        with plist.open("rb") as file:
            info = plistlib.load(file)
        info.pop("CFBundleIconName", None)
        info.update(CFBundleIconFile="AppIcon.icns", CFBundleName="GRIP",
                    CFBundleDisplayName="GRIP", CFBundleIdentifier="org.grip.desktop.viewer")
        with plist.open("wb") as file:
            plistlib.dump(info, file)
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(viewer)], check=True)
        viewer_archive = work / "grip-viewer.tar.gz"
        with tarfile.open(viewer_archive, "w:gz") as archive:
            archive.add(viewer, arcname="GRIP.app")

        data = [
            (ROOT / "assets", "assets"),
            (ROOT / "VERSION.md", "."),
            (ROOT / "HELP.md", "."),
            (ROOT / "generate_product_inventory.py", "."),
            (ROOT / "generate-github-local-apps-poster.py", "."),
            (ROOT / "display-poster-side-by-side.py", "."),
            (viewer_archive, "."),
        ]
        command = [
            str(cli), "pack", str(ROOT / "grip_gui.py"), "--name", "GRIP",
            "--product-name", "GRIP", "--product-version", get_version(),
            "--bundle-id", "org.grip.desktop", "--icon", str(icon),
            "--distpath", str(work / "dist"), "--yes",
        ]
        for path, target in data:
            command.extend(["--add-data", f"{path}:{target}"])
        for module in ("zoneinfo", "html", "dataclasses"):
            command.extend(["--hidden-import", module])
        subprocess.run(command, cwd=work, check=True)
        bundle = work / "dist" / "GRIP.app"
        bundle_plist = bundle / "Contents" / "Info.plist"
        with bundle_plist.open("rb") as file:
            bundle_info = plistlib.load(file)
        bundle_info["CFBundleShortVersionString"] = get_version()
        bundle_info["CFBundleVersion"] = get_version()
        with bundle_plist.open("wb") as file:
            plistlib.dump(bundle_info, file)
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(bundle)], check=True)
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(bundle, OUTPUT, symlinks=True)
    print(f"Built {OUTPUT}")


if __name__ == "__main__":
    main()
