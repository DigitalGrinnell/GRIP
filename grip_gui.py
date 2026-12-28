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

from generate_product_inventory import (
    ARCHIVE, EDITABLE_FIELDS, METADATA_FILE, PURPOSES, editable_project_path, read_inventory_root, read_project_fields,
    read_metadata_sources, save_metadata_fields,
)
from grip_version import get_version


ROOT = Path(__file__).resolve().parent
ASSETS_DIR = ROOT / "assets"
FOREST_GREEN = "#135731"
LIGHT_GREEN = "#E8F2E3"
DECLARED_BLUE = "#1565C0"
ARCHIVED_GRAY = "#666666"
SAVED_RED = "#C62828"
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
            "--inventory", str(inventory), "--output", str(poster),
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
        if (view_button.disabled == disabled and edit_button.disabled == disabled
                and status.value == previous_status):
            return False
        view_button.disabled = disabled
        edit_button.disabled = disabled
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
    def edit_inventory(_event: ft.ControlEvent) -> None:
        current = values()
        try:
            commands = build_commands(current, "inventory")
            scan_root = resolve_path(current["scan_dir"])
            report_path = resolve_path(current["inventory_output"])
            if read_inventory_root(report_path).resolve() != scan_root:
                raise ValueError("Inventory was generated for a different scan directory. Regenerate it first.")
            projects = read_project_fields(report_path)
            sources = read_metadata_sources(report_path)
        except (OSError, RuntimeError, UnicodeError, ValueError) as error:
            status.value = f"Could not edit inventory: {error}"
            page.update()
            return

        project_list = ft.ListView(expand=True, spacing=4)
        search = ft.TextField(label="Filter projects", color="#000000")
        controls: dict[str, dict[str, ft.TextField | ft.Dropdown]] = {}
        selections: dict[str, dict[str, ft.Checkbox]] = {}
        baselines: dict[str, dict[str, str]] = {}
        tiles: dict[str, ft.ListTile] = {}
        records = {project["Project"]: project for project in projects}
        saved_fields: set[tuple[str, str]] = set()
        metadata_projects: set[str] = set()

        def has_metadata(project_name: str) -> bool:
            config = editable_project_path(scan_root, project_name) / METADATA_FILE
            return not config.is_symlink() and config.is_file()

        def color_project(project_name: str) -> None:
            if any(name == project_name for name, _ in saved_fields):
                color, source = SAVED_RED, "Saved this session"
            elif project_name.startswith(f"{ARCHIVE}/"):
                color, source = ARCHIVED_GRAY, "In .out-of-the-way"
            elif project_name in metadata_projects:
                color, source = DECLARED_BLUE, "Has GRIP.yml"
            else:
                color, source = "#000000", "No GRIP.yml"
            tile = tiles[project_name]
            for text in (tile.title, tile.subtitle):
                if isinstance(text, ft.Text):
                    text.color = color
                    text.tooltip = source

        def color_field(project_name: str, label: str, field: ft.TextField | ft.Dropdown) -> None:
            declared = sources.get(project_name, {})
            if (project_name, label) in saved_fields:
                field.color = SAVED_RED
                field.tooltip = f"{label}: saved this session"
            elif label in declared and declared[label] == (field.value or ""):
                field.color = DECLARED_BLUE
                field.tooltip = f"{label}: from GRIP.yml"
            else:
                field.color = "#000000"
                field.tooltip = label

        def filter_projects(_event: ft.ControlEvent) -> None:
            query = (search.value or "").casefold().strip()
            project_list.controls = [tile for name, tile in tiles.items() if query in name.casefold()]
            page.update()

        def close_editor(_event: ft.ControlEvent) -> None:
            dirty = any(
                (field.value or "") != baselines[name][label]
                for name, fields in controls.items() for label, field in fields.items()
            )
            if not dirty:
                page.close(dialog)
                return

            old_title = dialog_title.value
            old_content, old_height = content_host.content, content_host.height
            old_actions = list(action_row.controls)

            def keep_editing(_event: ft.ControlEvent) -> None:
                dialog_title.value = old_title
                content_host.content, content_host.height = old_content, old_height
                action_row.controls = old_actions
                page.update()

            dialog_title.value = "Discard unsaved edits?"
            content_host.height = 120
            content_host.content = ft.Text("Unsaved field changes will be lost.")
            action_row.controls = [
                ft.TextButton("Keep editing", on_click=keep_editing),
                ft.TextButton("Discard", on_click=lambda _event: page.close(dialog)),
            ]
            page.update()

        selector_content = ft.Column([
            search, project_list,
            ft.Text("Blue: has GRIP.yml  |  Gray: .out-of-the-way  |  Red: saved this session",
                    selectable=True),
        ], expand=True)

        def show_projects(_event: ft.ControlEvent) -> None:
            dialog_title.value = "Choose a project"
            content_host.height = 550
            content_host.content = selector_content
            action_row.controls = [ft.TextButton("Close", on_click=close_editor)]
            page.update()

        def dialog_dismissed(_event: ft.ControlEvent) -> None:
            # Flet must finish popping the modal route before its control is removed.
            if dialog in page.overlay:
                page.overlay.remove(dialog)
                page.update()

        dialog_title = ft.Text("Choose a project", color=FOREST_GREEN)
        content_host = ft.Container(width=840, height=550, content=selector_content)
        action_row = ft.Row([ft.TextButton("Close", on_click=close_editor)],
                            alignment=ft.MainAxisAlignment.END)
        dialog = ft.AlertDialog(modal=True, title=dialog_title, content=content_host,
                                actions=[action_row], on_dismiss=dialog_dismissed)

        def open_project(project_name: str) -> None:
            project = records[project_name]
            if project_name not in controls:
                controls[project_name] = {}
                selections[project_name] = {}
                baselines[project_name] = {}
                for label in EDITABLE_FIELDS:
                    value = project[label]
                    field: ft.TextField | ft.Dropdown
                    if label == "Purpose":
                        field = ft.Dropdown(
                            value=value, expand=True,
                            options=[ft.dropdown.Option("", text="Unspecified")] + [
                                ft.dropdown.Option(purpose) for purpose in PURPOSES
                            ],
                        )
                    else:
                        field = ft.TextField(
                            value=value, expand=True,
                            multiline=label == "Description",
                            min_lines=4 if label == "Description" else None,
                            max_lines=8 if label == "Description" else None,
                        )
                    color_field(project_name, label, field)

                    controls[project_name][label] = field
                    selections[project_name][label] = ft.Checkbox(
                        label="Save", value=False, tooltip=f"Include {label} in Save selected",
                    )
                    baselines[project_name][label] = value

            editor_status = ft.Text(
                "Edited fields are checked automatically. Save selected refreshes the inventory once.",
                selectable=True,
            )
            legend = ft.Text("Blue: from GRIP.yml  |  Red: saved this session", selectable=True)
            form = ft.ListView(expand=True, spacing=16)
            saving = False

            def update_save_button(_event: ft.ControlEvent | None = None) -> None:
                save_button.disabled = saving or not any(box.value for box in selections[project_name].values())
                page.update()

            async def save_selected(selected: dict[str, str]) -> None:
                nonlocal saving
                saved = False
                try:
                    if read_inventory_root(report_path).resolve() != scan_root:
                        raise ValueError("Inventory scan directory changed; reopen the editor.")
                    await asyncio.to_thread(
                        save_metadata_fields, scan_root, project_name,
                        {EDITABLE_FIELDS[label]: value for label, value in selected.items()},
                    )
                    saved = True
                    for label, value in selected.items():
                        controls[project_name][label].value = value
                        saved_fields.add((project_name, label))
                        color_field(project_name, label, controls[project_name][label])
                        baselines[project_name][label] = value
                        selections[project_name][label].value = False
                    color_project(project_name)
                    editor_status.value = f"Saved {len(selected)} selected fields; refreshing inventory..."
                    page.update()
                    await asyncio.to_thread(run_commands, commands, False, "")
                    refreshed = read_project_fields(report_path)
                    refreshed_sources = read_metadata_sources(report_path)
                    sources.clear()
                    sources.update(refreshed_sources)
                    records.clear()
                    records.update({record["Project"]: record for record in refreshed})
                    for name, tile in tiles.items():
                        if name not in records:
                            tile.disabled = True
                            tile.subtitle = ft.Text("Project no longer appears in the inventory")
                        elif not tile.disabled:
                            full_name = records[name]["Display name"]
                            tile.subtitle = ft.Text(full_name) if full_name else None
                            try:
                                if has_metadata(name):
                                    metadata_projects.add(name)
                                else:
                                    metadata_projects.discard(name)
                            except ValueError:
                                tile.disabled = True
                                tile.subtitle = ft.Text("Unavailable or symbolic link; not editable")
                        color_project(name)
                    for name, inputs in controls.items():
                        if name not in records:
                            continue
                        for field_label, field in inputs.items():
                            if field.value == baselines[name][field_label]:
                                field.value = records[name][field_label]
                                baselines[name][field_label] = field.value or ""
                            color_field(name, field_label, field)
                    editor_status.value = f"Saved {len(selected)} selected fields; inventory refreshed."
                except (OSError, RuntimeError, UnicodeError, ValueError) as error:
                    prefix = "Saved, but inventory refresh failed" if saved else "Could not save"
                    editor_status.value = f"{prefix}: {error}"
                finally:
                    saving = False
                    form.disabled = False
                    back.disabled = False
                    close.disabled = False
                    update_save_button()

            def save_click(_event: ft.ControlEvent) -> None:
                nonlocal saving
                if saving:
                    return
                selected = {
                    label: controls[project_name][label].value or ""
                    for label, box in selections[project_name].items() if box.value
                }
                if not selected:
                    editor_status.value = "Check at least one field to save."
                    page.update()
                    return
                if "Description" in selected:
                    selected["Description"] = (
                        selected["Description"].replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
                    )
                saving = True
                form.disabled = True
                back.disabled = True
                close.disabled = True
                save_button.disabled = True
                editor_status.value = f"Saving {len(selected)} selected fields and refreshing inventory once..."
                page.update()
                page.run_task(save_selected, selected)

            save_button = ft.OutlinedButton(
                "Save selected", on_click=save_click, style=BUTTON_STYLE,
                disabled=not any(box.value for box in selections[project_name].values()),
            )

            for label, field in controls[project_name].items():
                checkbox = selections[project_name][label]

                def on_change(_event: ft.ControlEvent, label=label, field=field, checkbox=checkbox) -> None:
                    checkbox.value = (field.value or "") != baselines[project_name][label]
                    color_field(project_name, label, field)
                    update_save_button()

                field.on_change = on_change
                checkbox.on_change = update_save_button
                form.controls.append(ft.Column([
                    ft.Text(label, color=FOREST_GREEN),
                    ft.Row([
                        field, checkbox,
                    ], vertical_alignment=ft.CrossAxisAlignment.START),
                ], spacing=4))
            dialog_title.value = f"Edit metadata: {project_name}"
            content_host.content = ft.Column([
                editor_status, legend, form,
            ], expand=True)
            back = ft.TextButton("Back to projects", on_click=show_projects)
            close = ft.TextButton("Close", on_click=close_editor)
            action_row.controls = [back, close, save_button]
            page.update()

        for project in projects:
            name = project["Project"]
            try:
                declared = has_metadata(name)
            except ValueError:
                tiles[name] = ft.ListTile(
                    title=ft.Text(name), subtitle=ft.Text("Unavailable or symbolic link; not editable"),
                    disabled=True,
                )
                color_project(name)
                continue
            except (OSError, RuntimeError) as error:
                status.value = f"Could not check metadata for {name}: {error}"
                page.update()
                return
            tiles[name] = ft.ListTile(
                title=ft.Text(name), subtitle=ft.Text(project["Display name"]) if project["Display name"] else None,
                on_click=lambda _event, name=name: open_project(name),
            )
            if declared:
                metadata_projects.add(name)
            color_project(name)
        project_list.controls = list(tiles.values())
        search.on_change = filter_projects
        page.open(dialog)

    edit_button = ft.OutlinedButton("Edit metadata", disabled=True, on_click=edit_inventory,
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
        ft.Row([*buttons, edit_button, view_button], wrap=True),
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
