#!/usr/bin/env python3
"""Local desktop controls for GRIP's inventory and poster workflows."""

from __future__ import annotations

import asyncio
import json
import os
import runpy
import subprocess
import sys
import tarfile
import webbrowser
from pathlib import Path
from typing import Callable

import flet as ft

from grip_version import get_version


ROOT = Path(__file__).resolve().parent
ASSETS_DIR = ROOT / "assets"
FOREST_GREEN = "#135731"
LIGHT_GREEN = "#E8F2E3"
BUTTON_STYLE = ft.ButtonStyle(
    bgcolor={ft.ControlState.DEFAULT: LIGHT_GREEN, ft.ControlState.DISABLED: "#E8ECE5"},
    color={ft.ControlState.DEFAULT: FOREST_GREEN, ft.ControlState.DISABLED: "#6F756C"},
)
SETTINGS = Path.home() / "GRIP-data" / "settings.json"
FROZEN = getattr(sys, "frozen", False)
OUTPUT_DIR = SETTINGS.parent if FROZEN else ROOT
DEFAULTS = {
    "scan_dir": str(Path.home() / "GitHub"),
    "inventory_output": str(OUTPUT_DIR / "GitHub-Product-Inventory.md"),
    "poster_output": str(OUTPUT_DIR / "GitHub-Local-Apps-Poster.html"),
    "title": "GitHub Local Apps",
    "per_page": "5",
}


def help_path() -> Path:
    if FROZEN:
        bundle = Path(sys.executable).resolve().parent.parent.parent
        if bundle.suffix == ".app" and bundle.parent.name == "dist":
            project = bundle.parent.parent
            if (project / "grip_gui.py").is_file():
                return project / "HELP.md"
    return ROOT / "HELP.md"


def markdown_styles() -> ft.MarkdownStyleSheet:
    return ft.MarkdownStyleSheet(
        h1_text_style=ft.TextStyle(size=28, weight=ft.FontWeight.BOLD, color=FOREST_GREEN),
        h2_text_style=ft.TextStyle(size=22, weight=ft.FontWeight.BOLD, color=FOREST_GREEN),
        h3_text_style=ft.TextStyle(size=18, weight=ft.FontWeight.BOLD, color=FOREST_GREEN),
        h4_text_style=ft.TextStyle(size=16, weight=ft.FontWeight.BOLD, color=FOREST_GREEN),
        h5_text_style=ft.TextStyle(size=14, weight=ft.FontWeight.BOLD, color=FOREST_GREEN),
        h6_text_style=ft.TextStyle(size=14, weight=ft.FontWeight.BOLD, color=FOREST_GREEN),
        p_text_style=ft.TextStyle(color="#000000"),
        table_body_text_style=ft.TextStyle(color="#000000"),
    )


def load_settings() -> dict[str, str]:
    if not SETTINGS.exists():
        return DEFAULTS.copy()
    data = json.loads(SETTINGS.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or any(
        key in data and not isinstance(data[key], str) for key in DEFAULTS
    ):
        raise ValueError(f"Invalid settings in {SETTINGS}")
    return {key: data.get(key, value) for key, value in DEFAULTS.items()}


def save_settings(values: dict[str, str]) -> None:
    SETTINGS.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    SETTINGS.write_text(json.dumps(values, indent=2) + "\n", encoding="utf-8")
    SETTINGS.chmod(0o600)


def resolve_path(value: str) -> Path:
    path = Path(value.strip()).expanduser()
    if FROZEN and not path.is_absolute():
        path = OUTPUT_DIR / path
    return path.resolve()


def build_commands(values: dict[str, str], action: str) -> list[list[str]]:
    if action not in {"inventory", "poster", "viewer"}:
        raise ValueError(f"Unknown action: {action}")
    scan = resolve_path(values["scan_dir"])
    if not values["scan_dir"].strip() or not scan.is_dir():
        raise ValueError("Choose an existing scan directory.")
    if not values["inventory_output"].strip():
        raise ValueError("Enter an inventory output path.")
    inventory = resolve_path(values["inventory_output"])
    def command(script: str) -> list[str]:
        if FROZEN:
            return [sys.executable, "--grip-tool", script]
        return [sys.executable, str(ROOT / script)]

    commands = [command("generate_product_inventory.py") + [
                 "--scan-dir", str(scan), "--output", str(inventory), "--progress"]]
    if action != "inventory":
        if not values["poster_output"].strip():
            raise ValueError("Enter a poster output path.")
        poster = resolve_path(values["poster_output"])
        if poster.resolve() == inventory.resolve():
            raise ValueError("Inventory and poster output paths must be different.")
        try:
            per_page = int(values["per_page"])
        except ValueError as error:
            raise ValueError("Blocks per page must be a positive whole number.") from error
        if per_page < 1:
            raise ValueError("Blocks per page must be a positive whole number.")
        commands.append(command("generate-github-local-apps-poster.py") + [
            "--scan-dir", str(scan), "--output", str(poster),
            "--title", values["title"], "--per-page", str(per_page),
        ])
        if action == "viewer":
            commands.append(command("display-poster-side-by-side.py") + [str(poster)])
    return commands


def run_commands(
    commands: list[list[str]], open_poster: bool, poster_path: str,
    on_output: Callable[[str], None] | None = None,
) -> str:
    messages = []
    for command in commands:
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", bufsize=1, cwd=ROOT,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        ) as process:
            assert process.stdout is not None
            for line in process.stdout:
                messages.append(line)
                if on_output is not None:
                    on_output(line)
            returncode = process.wait()
        if returncode:
            raise RuntimeError("".join(messages).strip() or f"Command failed with exit code {returncode}")
    if open_poster and not webbrowser.open(resolve_path(poster_path).as_uri()):
        raise RuntimeError("Poster generated, but no browser could be opened.")
    return "".join(messages).strip()


def app(page: ft.Page) -> None:
    page.title = f"GRIP v{get_version()} - GitHub Repository Inventory and Posters"
    page.window.width = 1000
    page.window.height = 850
    page.padding = 20
    page.theme_mode = ft.ThemeMode.LIGHT
    page.theme = ft.Theme(color_scheme_seed=FOREST_GREEN)
    page.bgcolor = "#FAF8F1"
    startup_error = ""
    try:
        if FROZEN:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        saved = load_settings()
    except (OSError, ValueError, json.JSONDecodeError) as error:
        saved = DEFAULTS.copy()
        startup_error = f"Could not load settings: {error}"

    fields = {
        key: ft.TextField(label=label, value=saved[key], color="#000000", expand=True)
        for key, label in (
            ("scan_dir", "Local repositories folder"),
            ("inventory_output", "Product inventory output"),
            ("poster_output", "Poster output"),
            ("title", "Poster title"),
            ("per_page", "Blocks per page"),
        )
    }
    status = ft.Text(startup_error or "Ready. No GitHub account or network required.", selectable=True)
    log = ft.TextField(
        label="Status and log", multiline=True, read_only=True, min_lines=6, max_lines=12,
        align_label_with_hint=True, text_vertical_align=ft.VerticalAlignment.START, color="#000000",
    )
    progress = ft.ProgressBar(visible=False)
    buttons: list[ft.Control] = []
    busy = False

    def report_available() -> bool:
        path = fields["inventory_output"].value or ""
        if not path.strip():
            return False
        try:
            return resolve_path(path).is_file()
        except (OSError, RuntimeError, ValueError) as error:
            status.value = f"Could not check inventory: {error}"
            return False

    def refresh_view_button() -> bool:
        previous_status = status.value
        disabled = busy or not report_available()
        if view_button.disabled == disabled and status.value == previous_status:
            return False
        view_button.disabled = disabled
        return True

    def inventory_changed(_event: ft.ControlEvent) -> None:
        if refresh_view_button():
            page.update()

    def view_inventory(_event: ft.ControlEvent) -> None:
        path = fields["inventory_output"].value or ""
        try:
            if not path.strip():
                raise ValueError("Choose an inventory report.")
            report_path = resolve_path(path)
            report = report_path.read_text(encoding="utf-8")
        except (OSError, RuntimeError, UnicodeError, ValueError) as error:
            status.value = f"Could not open inventory: {error}"
            refresh_view_button()
            page.update()
            return
        markdown = ft.Markdown(
            report, selectable=True, extension_set=ft.MarkdownExtensionSet.GITHUB_WEB,
            auto_follow_links=False,
            md_style_sheet=markdown_styles(),
        )
        dialog = ft.AlertDialog(
            title=ft.Text(f"Inventory: {report_path.name}", color=FOREST_GREEN),
            content=ft.Container(
                width=840, height=550,
                content=ft.Column([
                    ft.Row([ft.Container(content=markdown, width=1200)], scroll=ft.ScrollMode.AUTO),
                ], scroll=ft.ScrollMode.AUTO),
            ),
        )
        dialog.actions = [ft.TextButton("Close", on_click=lambda _event: page.close(dialog))]
        page.open(dialog)

    view_button = ft.OutlinedButton("View inventory", disabled=True, on_click=view_inventory,
                                    style=BUTTON_STYLE)
    fields["inventory_output"].on_change = inventory_changed

    async def watch_inventory() -> None:
        while True:
            await asyncio.sleep(1)
            if refresh_view_button():
                page.update()

    def values() -> dict[str, str]:
        return {key: field.value or "" for key, field in fields.items()}

    def save_click(_event: ft.ControlEvent) -> None:
        try:
            save_settings(values())
            status.value = f"Settings saved to {SETTINGS}"
        except OSError as error:
            status.value = f"Could not save settings: {error}"
        page.update()

    def select_scan_dir(event: ft.FilePickerResultEvent) -> None:
        if event.path:
            fields["scan_dir"].value = event.path
            page.update()

    picker = ft.FilePicker(on_result=select_scan_dir)
    page.overlay.append(picker)

    async def execute(action: str) -> None:
        nonlocal busy
        try:
            current = values()
            commands = build_commands(current, action)
        except ValueError as error:
            status.value = str(error)
            page.update()
            return
        for button in buttons:
            button.disabled = True
        busy = True
        refresh_view_button()
        progress.visible = True
        status.value = "Running..."
        log.value = "Starting inventory scan...\n"
        page.update()
        loop = asyncio.get_running_loop()

        def append_output(line: str) -> None:
            log.value = (log.value or "") + line
            if line.startswith("Scanning: "):
                status.value = f"Running... {line.rstrip()}"
            page.update()

        def forward_output(line: str) -> None:
            loop.call_soon_threadsafe(append_output, line)

        try:
            await asyncio.to_thread(
                run_commands, commands, action == "poster", current["poster_output"], forward_output
            )
            status.value = "Completed."
        except (OSError, RuntimeError) as error:
            message = str(error)
            status.value = f"Failed: {message.splitlines()[-1] if message else type(error).__name__}"
            if message and message not in (log.value or ""):
                log.value = (log.value or "") + f"{message}\n"
        finally:
            busy = False
            for button in buttons:
                button.disabled = False
            refresh_view_button()
            progress.visible = False
            page.update()

    def start(action: str):
        def click(_event: ft.ControlEvent) -> None:
            page.run_task(execute, action)
        return click

    help_markdown = ft.Markdown(
        selectable=True, extension_set=ft.MarkdownExtensionSet.GITHUB_WEB,
        auto_follow_links=False, md_style_sheet=markdown_styles(),
    )
    help_error = ft.Text(visible=False, selectable=True)

    def show_help(event: ft.ControlEvent) -> None:
        if event.data != "true":
            return
        path = help_path()
        try:
            help_markdown.value = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            help_markdown.value = ""
            help_error.value = f"Could not load Help from {path}: {error}"
            help_error.visible = True
        else:
            help_error.visible = False
        page.update()

    buttons.extend([
        ft.ElevatedButton("Generate inventory", on_click=start("inventory"), style=BUTTON_STYLE),
        ft.ElevatedButton("Generate and open poster", on_click=start("poster"), style=BUTTON_STYLE),
        ft.ElevatedButton("Generate side-by-side viewer", on_click=start("viewer"), style=BUTTON_STYLE),
    ])
    page.add(ft.Column([
        ft.Container(
            content=ft.Row([
                ft.Image(src="grip-icon.png", width=72, height=72,
                         semantics_label="GRIP logo: a hand holding a sheet of paper"),
                ft.Column([
                    ft.Text(f"GRIP v{get_version()}", size=28, weight=ft.FontWeight.BOLD, color=FOREST_GREEN),
                    ft.Text("GitHub Repository Inventory and Posters", color=FOREST_GREEN),
                ], expand=True),
            ]),
            bgcolor=LIGHT_GREEN, padding=16, border_radius=12,
        ),
        ft.Text("Scans local files only. Poster and viewer actions also refresh the product inventory."),
        ft.Row([
            fields["scan_dir"],
            ft.OutlinedButton("Choose folder", on_click=lambda _event: picker.get_directory_path(),
                              style=BUTTON_STYLE),
        ]),
        fields["inventory_output"],
        fields["poster_output"],
        ft.Row([fields["title"], fields["per_page"]]),
        ft.Row([*buttons, view_button], wrap=True),
        ft.Row([ft.OutlinedButton("Save settings", on_click=save_click, style=BUTTON_STYLE)]),
        ft.ExpansionTile(
            title=ft.Text("Help", color=FOREST_GREEN),
            controls=[help_markdown, help_error], on_change=show_help,
            expanded_cross_axis_alignment=ft.CrossAxisAlignment.START,
        ),
        ft.Semantics(content=status, live_region=True, container=True),
        progress,
        log,
        ft.Text("Side-by-side viewer creates a macOS Desktop shortcut. Review reports before sharing.",
                size=12),
    ], scroll=ft.ScrollMode.AUTO, expand=True))
    refresh_view_button()
    page.update()
    page.run_task(watch_inventory)


def main() -> None:
    if FROZEN and len(sys.argv) > 2 and sys.argv[1] == "--grip-tool":
        name = sys.argv[2]
        if name not in {
            "generate_product_inventory.py", "generate-github-local-apps-poster.py",
            "display-poster-side-by-side.py",
        }:
            raise SystemExit(f"Unknown GRIP tool: {name}")
        script = ROOT / name
        sys.argv = [str(script), *sys.argv[3:]]
        runpy.run_path(str(script), run_name="__main__")
        return
    if FROZEN and sys.platform == "darwin":
        from flet.utils import safe_tar_extractall

        viewer_dir = ROOT / "viewer"
        viewer_dir.mkdir(exist_ok=True)
        with tarfile.open(ROOT / "grip-viewer.tar.gz", "r:gz") as archive:
            safe_tar_extractall(archive, str(viewer_dir))
        os.environ["FLET_VIEW_PATH"] = str(viewer_dir)
    ft.app(target=app, assets_dir=str(ASSETS_DIR))


if __name__ == "__main__":
    main()
