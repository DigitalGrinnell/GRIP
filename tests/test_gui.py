import asyncio
import importlib.util
import os
import re
import tempfile
import threading
import unittest
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch


if importlib.util.find_spec("flet") is not None:
    import grip_gui
else:
    grip_gui = None


@unittest.skipIf(grip_gui is None, "optional Flet dependencies are not installed")
class GuiTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.scan = self.root / "repos"
        repo = self.scan / "TEST"
        (repo / ".git").mkdir(parents=True)
        (repo / "README.md").write_text("# TEST\n\nLocal test description.\n", encoding="utf-8")
        self.values = {
            "scan_dir": str(self.scan),
            "inventory_output": str(self.root / "inventory.md"),
            "poster_output": str(self.root / "poster.html"),
            "title": "Local Apps",
            "per_page": "4",
        }

    def test_commands_run_local_workflows_and_reject_invalid_settings(self):
        commands = grip_gui.build_commands(self.values, "poster")
        log = grip_gui.run_commands(commands, False, self.values["poster_output"])
        self.assertIn("Wrote poster", log)
        self.assertIn("TEST", (self.root / "inventory.md").read_text())
        self.assertIn("Local test description", (self.root / "poster.html").read_text())
        viewer = grip_gui.build_commands(self.values, "viewer")
        self.assertEqual(len(viewer), 3)
        self.assertEqual(Path(viewer[-1][-1]), Path(self.values["poster_output"]).resolve())
        for key, value in (("per_page", "0"), ("per_page", "abc"),
                           ("poster_output", self.values["inventory_output"])):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                grip_gui.build_commands({**self.values, key: value}, "poster")

    def test_saved_settings_and_invalid_settings(self):
        with patch.object(grip_gui, "SETTINGS", self.root / "data/settings.json"):
            grip_gui.save_settings(self.values)
            self.assertEqual(grip_gui.load_settings(), self.values)
            grip_gui.SETTINGS.write_text('{"per_page": 5}', encoding="utf-8")
            with self.assertRaises(ValueError):
                grip_gui.load_settings()

    def test_gui_inventory_button_runs_and_displays_result(self):
        page = MagicMock()
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        column = page.add.call_args.args[0]
        buttons = column.controls[6].controls
        buttons[0].on_click(None)
        task, action = page.run_task.call_args.args
        asyncio.run(task(action))
        self.assertTrue(column.controls[9].live_region)
        self.assertIn("Completed", column.controls[9].content.value)
        self.assertIn("Starting inventory scan...", column.controls[11].value)
        self.assertIn("Scanning: TEST", column.controls[11].value)
        self.assertIn("Wrote", column.controls[11].value)
        self.assertEqual(column.controls[11].text_vertical_align, grip_gui.ft.VerticalAlignment.START.value)
        self.assertTrue(column.controls[11].align_label_with_hint)
        self.assertFalse(buttons[0].disabled)
        self.assertFalse(buttons[-1].disabled)

    def test_status_live_region_serializes_container_for_flet(self):
        page = MagicMock()
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        controls = page.add.call_args.args[0].controls
        region = controls[9]
        self.assertEqual(region._build_add_commands()[0].attrs.get("container"), "true")
        self.assertIn("Ready.", region.content.value)
        self.assertEqual(controls[11].label, "Status and log")
        self.assertTrue(controls[11].read_only)

    def test_running_and_failed_operations_report_status_and_log(self):
        page = MagicMock()
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        column = page.add.call_args.args[0]
        buttons = column.controls[6].controls
        status = column.controls[9].content
        progress = column.controls[10]
        log = column.controls[11]
        buttons[0].on_click(None)
        task, action = page.run_task.call_args.args

        async def verify():
            started = asyncio.Event()
            release = asyncio.Event()

            async def fail_after_start(_runner, _commands, _open_poster, _poster_path, on_output):
                on_output("Scanning: TEST\n")
                await asyncio.sleep(0)
                started.set()
                await release.wait()
                raise RuntimeError("deliberate failure")

            with patch.object(grip_gui.asyncio, "to_thread", side_effect=fail_after_start):
                operation = asyncio.create_task(task(action))
                await asyncio.wait_for(started.wait(), timeout=5)
                self.assertEqual(status.value, "Running... Scanning: TEST")
                self.assertIn("Scanning: TEST", log.value)
                self.assertTrue(progress.visible)
                self.assertTrue(all(button.disabled for button in buttons))
                release.set()
                await operation

            self.assertEqual(status.value, "Failed: deliberate failure")
            self.assertIn("deliberate failure", log.value)
            self.assertIn("Scanning: TEST", log.value)
            self.assertFalse(progress.visible)
            self.assertFalse(buttons[0].disabled)

        asyncio.run(verify())

    def test_command_output_is_delivered_before_process_exits(self):
        release = self.root / "release"
        received = []
        started = threading.Event()
        errors = []
        code = (
            "import pathlib, sys, time; "
            "print('first line'); "
            "p = pathlib.Path(sys.argv[1]); "
            "exec('while not p.exists():\\n time.sleep(0.01)'); "
            "print('last line')"
        )

        def on_output(line):
            received.append(line)
            started.set()

        def run():
            try:
                grip_gui.run_commands(
                    [[grip_gui.sys.executable, "-c", code, str(release)]], False,
                    self.values["poster_output"], on_output,
                )
            except Exception as error:
                errors.append(error)

        worker = threading.Thread(target=run)
        worker.start()
        try:
            self.assertTrue(started.wait(10), "No output arrived while the process was running")
            self.assertTrue(worker.is_alive())
            self.assertEqual(received, ["first line\n"])
        finally:
            release.touch()
            worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(received, ["first line\n", "last line\n"])

    def test_save_button_is_visible_and_saves_settings(self):
        page = MagicMock()
        with patch.object(grip_gui, "SETTINGS", self.root / "settings.json"):
            with patch.object(grip_gui, "load_settings", return_value=self.values):
                grip_gui.app(page)
            column = page.add.call_args.args[0]
            save_button = column.controls[7].controls[0]
            self.assertIsInstance(save_button, grip_gui.ft.OutlinedButton)
            self.assertEqual(save_button.style.bgcolor[grip_gui.ft.ControlState.DEFAULT], "#E8F2E3")
            save_button.on_click(None)
            self.assertEqual(grip_gui.load_settings(), self.values)
            self.assertIn("Settings saved", column.controls[9].content.value)

    def test_help_metadata_example_is_used_by_inventory(self):
        import generate_product_inventory

        page = MagicMock()
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        help_section = page.add.call_args.args[0].controls[8]
        help_section.on_change(SimpleNamespace(data="true"))
        markdown = help_section.controls[0]
        self.assertTrue(markdown.selectable)
        example = re.search(r"```yaml\n(.*?)\n```", markdown.value, re.S)
        self.assertIsNotNone(example)
        assert example is not None
        project_dir = self.scan / "TEST"
        (project_dir / "GRIP.yml").write_text(example[1], encoding="utf-8")
        (project_dir / "main.py").write_text("import flet\n", encoding="utf-8")
        project = generate_product_inventory.inspect(project_dir, "TEST")
        website, app = project.products
        self.assertEqual((website.name, website.url), ("Gallery", "https://gallery.example.org/"))
        self.assertIn("declared active", website.evidence)
        self.assertEqual((app.kind, app.name), ("App", "Gallery"))
        self.assertEqual(project.banner, "GALLERY")

    def test_help_reloads_edits_and_reports_read_errors(self):
        help_file = self.root / "HELP.md"
        help_file.write_text("## First version\n", encoding="utf-8")
        page = MagicMock()
        with patch.object(grip_gui, "load_settings", return_value=self.values), \
             patch.object(grip_gui, "help_path", return_value=help_file):
            grip_gui.app(page)
            help_section = page.add.call_args.args[0].controls[8]
            markdown, error = help_section.controls
            help_section.on_change(SimpleNamespace(data="true"))
            self.assertEqual(markdown.value, "## First version\n")
            self.assertFalse(error.visible)

            help_file.write_text("## Edited version\n", encoding="utf-8")
            help_section.on_change(SimpleNamespace(data="false"))
            self.assertEqual(markdown.value, "## First version\n")
            help_section.on_change(SimpleNamespace(data="true"))
            self.assertEqual(markdown.value, "## Edited version\n")

            help_file.unlink()
            help_section.on_change(SimpleNamespace(data="true"))
            self.assertEqual(markdown.value, "")
            self.assertTrue(error.visible)
            self.assertIn("Could not load Help", error.value)

    def test_packaged_help_uses_editable_repository_or_bundled_copy(self):
        project = self.root / "project"
        project.mkdir()
        (project / "grip_gui.py").touch()
        executable = project / "dist/GRIP.app/Contents/MacOS/GRIP"
        extracted = self.root / "extracted"
        with patch.object(grip_gui, "FROZEN", True), \
             patch.object(grip_gui, "ROOT", extracted), \
             patch.object(grip_gui.sys, "executable", str(executable)):
            self.assertEqual(grip_gui.help_path(), (project / "HELP.md").resolve())
        with patch.object(grip_gui, "FROZEN", True), \
             patch.object(grip_gui, "ROOT", extracted), \
             patch.object(grip_gui.sys, "executable", str(self.root / "GRIP.app/Contents/MacOS/GRIP")):
            self.assertEqual(grip_gui.help_path(), extracted / "HELP.md")

    def test_inventory_viewer_tracks_selected_report_and_displays_markdown(self):
        page = MagicMock()
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        column = page.add.call_args.args[0]
        inventory_field = column.controls[3]
        view_button = column.controls[6].controls[-1]
        self.assertTrue(view_button.disabled)

        report = self.root / "inventory.md"
        report.write_text("# Inventory\n\n| Project | Type |\n| --- | --- |\n| TEST | App |\n",
                          encoding="utf-8")
        inventory_field.on_change(None)
        self.assertFalse(view_button.disabled)
        view_button.on_click(None)
        dialog = page.open.call_args.args[0]
        markdown = dialog.content.content.controls[0].controls[0].content
        self.assertIn("| TEST | App |", markdown.value)
        self.assertTrue(markdown.selectable)
        self.assertEqual(dialog.title.color, "#135731")
        for level in range(1, 7):
            self.assertEqual(getattr(markdown.md_style_sheet, f"h{level}_text_style").color, "#135731")
        self.assertEqual(markdown.md_style_sheet.p_text_style.color, "#000000")
        self.assertEqual(markdown.md_style_sheet.table_body_text_style.color, "#000000")

        report.unlink()
        view_button.on_click(None)
        self.assertTrue(view_button.disabled)
        self.assertIn("Could not open inventory", column.controls[9].content.value)
        inventory_field.value = str(self.root / "other.md")
        inventory_field.on_change(None)
        self.assertTrue(view_button.disabled)

    def test_metadata_editor_saves_checked_fields_and_refreshes_inventory_once(self):
        page = MagicMock()
        grip_gui.run_commands(grip_gui.build_commands(self.values, "inventory"), False, "")
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        edit_button = page.add.call_args.args[0].controls[6].controls[-2]
        self.assertFalse(edit_button.disabled)
        edit_button.on_click(None)
        selector = page.open.call_args.args[0]
        search, projects, _ = selector.content.content.controls
        self.assertEqual(len(projects.controls), 1)
        projects.controls[0].on_click(None)
        dialog = page.open.call_args.args[0]
        message, legend, form = dialog.content.content.controls
        self.assertIn("TEST", dialog.title.value)
        self.assertEqual(len(form.controls), 6)
        save = dialog.actions[0].controls[2]
        self.assertTrue(save.disabled)
        name_field, select_name = form.controls[0].controls[1].controls
        banner_field, select_banner = form.controls[1].controls[1].controls
        description_field = form.controls[2].controls[1].controls[0]
        self.assertTrue(description_field.multiline)
        self.assertGreaterEqual(description_field.min_lines, 4)
        self.assertIsNone(description_field.input_filter)
        self.assertEqual(form.controls[2].controls[0].value, "Description")
        name_field.value = 'A "quoted" name'
        name_field.on_change(None)
        banner_field.value = "UNSAVED"
        banner_field.on_change(None)
        self.assertTrue(select_name.value)
        self.assertTrue(select_banner.value)
        select_banner.value = False
        select_banner.on_change(None)
        for index, value in (
            (2, "A long description that wraps in the editor. " * 12),
            (3, "https://gallery.example.org/"),
            (4, "active"),
        ):
            field = form.controls[index].controls[1].controls[0]
            field.value = value
            field.on_change(None)
        self.assertFalse(save.disabled)
        save.on_click(None)
        task, *args = page.run_task.call_args.args
        page.run_task.reset_mock()
        save.on_click(None)
        page.run_task.assert_not_called()
        self.assertTrue(form.disabled)
        self.assertTrue(all(button.disabled for button in dialog.actions[0].controls))
        with patch.object(grip_gui, "run_commands", wraps=grip_gui.run_commands) as refresh:
            asyncio.run(task(*args))
        refresh.assert_called_once()
        config = (self.scan / "TEST" / "GRIP.yml").read_text(encoding="utf-8")
        self.assertIn('display_name: "A \\"quoted\\" name"', config)
        self.assertNotIn("banner:", config)
        self.assertEqual(banner_field.value, "UNSAVED")
        self.assertIn("inventory refreshed", message.value)
        self.assertIn('A "quoted" name', (self.root / "inventory.md").read_text(encoding="utf-8"))
        self.assertEqual(projects.controls[0].subtitle.value, 'A "quoted" name')
        self.assertFalse(form.disabled)
        self.assertTrue(save.disabled)
        self.assertFalse(any(row.controls[1].controls[1].value for row in form.controls))
        for index, key in ((2, "description"), (3, "homepage"), (4, "status")):
            value = form.controls[index].controls[1].controls[0].value
            saved_value = "A long description that wraps in the editor. " * 12 if index == 2 else value
            self.assertIn(f'{key}: "{saved_value}"', config)
            self.assertIn(value, (self.root / "inventory.md").read_text())
        select_banner.value = True
        select_banner.on_change(None)
        save.on_click(None)
        task, *args = page.run_task.call_args.args
        asyncio.run(task(*args))
        self.assertIn('banner: "UNSAVED"', (self.scan / "TEST" / "GRIP.yml").read_text())
        self.assertIn("| UNSAVED |", (self.root / "inventory.md").read_text())
        dialog._build_add_commands()

    def test_description_edits_save_line_breaks_as_spaces_and_preserve_unchecked_drafts(self):
        page = MagicMock()
        grip_gui.run_commands(grip_gui.build_commands(self.values, "inventory"), False, "")
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        page.add.call_args.args[0].controls[6].controls[-2].on_click(None)
        dialog = page.open.call_args.args[0]
        dialog.content.content.controls[1].controls[0].on_click(None)
        message, _, form = dialog.content.content.controls
        description, checkbox = form.controls[2].controls[1].controls
        name, _ = form.controls[0].controls[1].controls
        description.value = "First line\r\nSecond line\nThird\rFourth"
        description.on_change(None)
        self.assertTrue(checkbox.value)
        checkbox.value = False
        checkbox.on_change(None)
        name.value = "Selected name"
        name.on_change(None)
        dialog.actions[0].controls[2].on_click(None)
        task, *args = page.run_task.call_args.args
        asyncio.run(task(*args))
        self.assertEqual(description.value, "First line\r\nSecond line\nThird\rFourth")
        self.assertNotIn("description:", (self.scan / "TEST" / "GRIP.yml").read_text())

        checkbox.value = True
        checkbox.on_change(None)
        dialog.actions[0].controls[2].on_click(None)
        task, *args = page.run_task.call_args.args
        asyncio.run(task(*args))
        self.assertIn("inventory refreshed", message.value)
        self.assertEqual(description.value, "First line Second line Third Fourth")
        self.assertIn('description: "First line Second line Third Fourth"',
                      (self.scan / "TEST" / "GRIP.yml").read_text())
        self.assertFalse(checkbox.value)
        dialog.actions[0].controls[1].on_click(None)
        page.close.assert_called_once_with(dialog)

    def test_description_remains_editable_after_save_validation_failure(self):
        page = MagicMock()
        grip_gui.run_commands(grip_gui.build_commands(self.values, "inventory"), False, "")
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        page.add.call_args.args[0].controls[6].controls[-2].on_click(None)
        dialog = page.open.call_args.args[0]
        dialog.content.content.controls[1].controls[0].on_click(None)
        message, _, form = dialog.content.content.controls
        description, checkbox = form.controls[2].controls[1].controls
        homepage, _ = form.controls[3].controls[1].controls
        description.value = "Draft\nwith two lines"
        description.on_change(None)
        homepage.value = "not a URL"
        homepage.on_change(None)
        dialog.actions[0].controls[2].on_click(None)
        task, *args = page.run_task.call_args.args
        asyncio.run(task(*args))
        self.assertIn("Could not save", message.value)
        self.assertEqual(description.value, "Draft\nwith two lines")
        self.assertTrue(checkbox.value)
        self.assertFalse(form.disabled)

    def test_metadata_editor_selects_saves_and_clears_controlled_purpose(self):
        project = self.scan / "TEST"
        (project / "GRIP.yml").write_text('purpose: "app"\n', encoding="utf-8")
        grip_gui.run_commands(grip_gui.build_commands(self.values, "inventory"), False, "")
        page = MagicMock()
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        page.add.call_args.args[0].controls[6].controls[-2].on_click(None)
        dialog = page.open.call_args.args[0]
        dialog.content.content.controls[1].controls[0].on_click(None)
        form = dialog.content.content.controls[2]
        purpose, checkbox = form.controls[5].controls[1].controls
        self.assertIsInstance(purpose, grip_gui.ft.Dropdown)
        self.assertEqual([option.key for option in purpose.options], ["", "app", "r&d", "website", "hybrid"])
        self.assertEqual(purpose.value, "app")
        self.assertEqual(purpose.color, grip_gui.DECLARED_BLUE)
        for value in ("r&d", ""):
            purpose.value = value
            purpose.on_change(None)
            self.assertTrue(checkbox.value)
            save = dialog.actions[0].controls[2]
            self.assertFalse(save.disabled)
            save.on_click(None)
            task, *args = page.run_task.call_args.args
            asyncio.run(task(*args))
            self.assertIn(f'purpose: "{value}"', (project / "GRIP.yml").read_text())
            self.assertEqual(grip_gui.read_project_fields(self.root / "inventory.md")[0]["Purpose"], value)
            self.assertEqual(purpose.color, grip_gui.SAVED_RED)
            self.assertFalse(checkbox.value)
        dialog._build_add_commands()

    def test_metadata_editor_reports_refresh_failure_after_saving(self):
        page = MagicMock()
        grip_gui.run_commands(grip_gui.build_commands(self.values, "inventory"), False, "")
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        page.add.call_args.args[0].controls[6].controls[-2].on_click(None)
        selector = page.open.call_args.args[0]
        _, projects, _ = selector.content.content.controls
        projects.controls[0].on_click(None)
        dialog = page.open.call_args.args[0]
        message, legend, form = dialog.content.content.controls
        field, checkbox = form.controls[0].controls[1].controls
        field.value = "Saved Name"
        field.on_change(None)
        dialog.actions[0].controls[2].on_click(None)
        task, *args = page.run_task.call_args.args
        with patch.object(grip_gui, "run_commands", side_effect=RuntimeError("refresh failed")):
            asyncio.run(task(*args))
        self.assertIn("Saved, but inventory refresh failed", message.value)
        self.assertIn('display_name: "Saved Name"', (self.scan / "TEST" / "GRIP.yml").read_text())
        self.assertEqual(field.color, grip_gui.SAVED_RED)
        self.assertEqual(projects.controls[0].title.color, grip_gui.SAVED_RED)
        self.assertFalse(form.disabled)
        self.assertFalse(checkbox.value)
        self.assertTrue(dialog.actions[0].controls[2].disabled)

    def test_project_list_colors_track_location_metadata_and_saved_session(self):
        (self.scan / "TEST" / "GRIP.yml").write_text("", encoding="utf-8")
        (self.scan / "PLAIN").mkdir()
        (self.scan / "LINKED").mkdir()
        (self.scan / "LINKED" / "GRIP.yml").symlink_to(self.scan / "TEST" / "GRIP.yml")
        archived = self.scan / ".out-of-the-way"
        (archived / "ARCHIVED").mkdir(parents=True)
        (archived / "DECLARED").mkdir()
        (archived / "DECLARED" / "GRIP.yml").write_text('display_name: "Archived name"\n')
        grip_gui.run_commands(grip_gui.build_commands(self.values, "inventory"), False, "")
        page = MagicMock()
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        edit_button = page.add.call_args.args[0].controls[6].controls[-2]
        edit_button.on_click(None)
        dialog = page.open.call_args.args[0]
        search, projects, legend = dialog.content.content.controls
        self.assertIn("Gray:", legend.value)
        tiles = {tile.title.value: tile for tile in projects.controls}
        self.assertEqual(tiles["PLAIN"].title.color, "#000000")
        self.assertEqual(tiles["LINKED"].title.color, "#000000")
        self.assertEqual(tiles["TEST"].title.color, grip_gui.DECLARED_BLUE)
        self.assertEqual(tiles[".out-of-the-way/ARCHIVED"].title.color, grip_gui.ARCHIVED_GRAY)
        archived_tile = tiles[".out-of-the-way/DECLARED"]
        self.assertEqual(archived_tile.title.color, grip_gui.ARCHIVED_GRAY)
        self.assertEqual(archived_tile.subtitle.color, grip_gui.ARCHIVED_GRAY)

        search.value = "declared"
        search.on_change(None)
        self.assertEqual(projects.controls, [archived_tile])
        archived_tile.on_click(None)
        field, checkbox = dialog.content.content.controls[2].controls[0].controls[1].controls
        field.value = "Saved archived name"
        field.on_change(None)
        dialog.actions[0].controls[2].on_click(None)
        task, *args = page.run_task.call_args.args
        asyncio.run(task(*args))
        self.assertEqual(archived_tile.title.color, grip_gui.SAVED_RED)
        self.assertEqual(archived_tile.subtitle.color, grip_gui.SAVED_RED)
        dialog.actions[0].controls[0].on_click(None)
        self.assertEqual(projects.controls, [archived_tile])
        dialog.actions[0].controls[0].on_click(None)
        edit_button.on_click(None)
        reopened = page.open.call_args.args[0]
        tiles = {tile.title.value: tile for tile in reopened.content.content.controls[1].controls}
        self.assertEqual(tiles[".out-of-the-way/DECLARED"].title.color, grip_gui.ARCHIVED_GRAY)
        tiles["PLAIN"].on_click(None)
        form = reopened.content.content.controls[2]
        homepage, select_homepage = form.controls[3].controls[1].controls
        homepage.value = "not a URL"
        homepage.on_change(None)
        reopened.actions[0].controls[2].on_click(None)
        task, *args = page.run_task.call_args.args
        asyncio.run(task(*args))
        self.assertEqual(tiles["PLAIN"].title.color, "#000000")
        name, select_name = form.controls[0].controls[1].controls
        name.value = "New name"
        name.on_change(None)
        select_homepage.value = False
        select_homepage.on_change(None)
        reopened.actions[0].controls[2].on_click(None)
        task, *args = page.run_task.call_args.args
        asyncio.run(task(*args))
        self.assertEqual(tiles["PLAIN"].title.color, grip_gui.SAVED_RED)
        homepage.value = ""
        reopened.actions[0].controls[1].on_click(None)
        edit_button.on_click(None)
        reopened = page.open.call_args.args[0]
        tiles = {tile.title.value: tile for tile in reopened.content.content.controls[1].controls}
        self.assertEqual(tiles["PLAIN"].title.color, grip_gui.DECLARED_BLUE)

    def test_metadata_colors_track_sources_saves_and_editor_session(self):
        project = self.scan / "TEST"
        (project / "GRIP.yml").write_text(
            'display_name: "Declared name"\ndescription: ""\nstatus: "active"\n',
            encoding="utf-8",
        )
        grip_gui.run_commands(grip_gui.build_commands(self.values, "inventory"), False, "")
        page = MagicMock()
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        edit_button = page.add.call_args.args[0].controls[6].controls[-2]
        edit_button.on_click(None)
        dialog = page.open.call_args.args[0]
        _, projects, _ = dialog.content.content.controls
        projects.controls[0].on_click(None)
        _, legend, form = dialog.content.content.controls
        self.assertIn("Blue:", legend.value)
        fields = [row.controls[1].controls[0] for row in form.controls]
        self.assertEqual([field.color for field in fields], [
            grip_gui.DECLARED_BLUE, "#000000", "#000000", "#000000", grip_gui.DECLARED_BLUE,
            "#000000",
        ])
        fields[0].value = "Changed but unsaved"
        fields[0].on_change(None)
        self.assertEqual(fields[0].color, "#000000")
        fields[0].value = "Declared name"
        fields[0].on_change(None)
        self.assertEqual(fields[0].color, grip_gui.DECLARED_BLUE)
        fields[1].value = "CUSTOM"
        fields[1].on_change(None)
        dialog.actions[0].controls[2].on_click(None)
        task, *args = page.run_task.call_args.args
        asyncio.run(task(*args))
        self.assertEqual(fields[1].color, grip_gui.SAVED_RED)
        self.assertEqual(fields[0].color, grip_gui.DECLARED_BLUE)
        dialog.actions[0].controls[0].on_click(None)
        projects.controls[0].on_click(None)
        self.assertEqual(dialog.content.content.controls[2].controls[1].controls[1].controls[0].color,
                         grip_gui.SAVED_RED)
        dialog.actions[0].controls[1].on_click(None)
        edit_button.on_click(None)
        reopened = page.open.call_args.args[0]
        reopened.content.content.controls[1].controls[0].on_click(None)
        self.assertEqual(reopened.content.content.controls[2].controls[1].controls[1].controls[0].color,
                         grip_gui.DECLARED_BLUE)

    def test_metadata_colors_do_not_claim_edited_report_values_or_failed_saves(self):
        project = self.scan / "TEST"
        (project / "GRIP.yml").write_text('display_name: "Declared"\n', encoding="utf-8")
        grip_gui.run_commands(grip_gui.build_commands(self.values, "inventory"), False, "")
        report = self.root / "inventory.md"
        report.write_text(report.read_text().replace("| TEST | Declared |", "| TEST | Edited report |"))
        page = MagicMock()
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        page.add.call_args.args[0].controls[6].controls[-2].on_click(None)
        dialog = page.open.call_args.args[0]
        dialog.content.content.controls[1].controls[0].on_click(None)
        message, _, form = dialog.content.content.controls
        self.assertEqual(form.controls[0].controls[1].controls[0].color, "#000000")
        homepage, checkbox = form.controls[3].controls[1].controls
        homepage.value = "not a URL"
        homepage.on_change(None)
        name = form.controls[0].controls[1].controls[0]
        name.value = "Should not be saved"
        name.on_change(None)
        dialog.actions[0].controls[2].on_click(None)
        task, *args = page.run_task.call_args.args
        with patch.object(grip_gui, "run_commands") as refresh:
            asyncio.run(task(*args))
        refresh.assert_not_called()
        self.assertIn("Could not save", message.value)
        self.assertEqual(homepage.color, "#000000")
        self.assertEqual(name.color, "#000000")
        self.assertEqual((project / "GRIP.yml").read_text(), 'display_name: "Declared"\n')
        self.assertTrue(checkbox.value)
        self.assertFalse(dialog.actions[0].controls[2].disabled)

    def test_metadata_selection_filter_and_preserves_unsaved_drafts(self):
        other = self.scan / "OTHER"
        other.mkdir()
        grip_gui.run_commands(grip_gui.build_commands(self.values, "inventory"), False, "")
        page = MagicMock()
        page.overlay = []
        page.open.side_effect = lambda dialog: (
            page.overlay.append(dialog) if dialog not in page.overlay else None
        )
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        page.add.call_args.args[0].controls[6].controls[-2].on_click(None)
        selector = page.open.call_args.args[0]
        title, content, actions = selector.title, selector.content, selector.actions[0]
        search, projects, _ = selector.content.content.controls
        search.value = "test"
        search.on_change(None)
        self.assertEqual([item.title.value for item in projects.controls], ["TEST"])
        projects.controls[0].on_click(None)
        dialog = page.open.call_args.args[0]
        _, _, form = dialog.content.content.controls
        name_field = form.controls[0].controls[1].controls[0]
        original_name = name_field.value
        name_field.value = "Unsaved draft"
        name_field.on_change(None)
        dialog.actions[0].controls[0].on_click(None)
        self.assertEqual(selector.title.value, "Choose a project")
        self.assertIn(dialog, page.overlay)
        self.assertEqual(page.open.call_count, 1)
        self.assertIs(selector.title, title)
        self.assertIs(selector.content, content)
        self.assertIs(selector.actions[0], actions)
        projects.controls[0].on_click(None)
        reopened = page.open.call_args.args[0]
        self.assertIs(reopened, selector)
        self.assertEqual(reopened.content.content.controls[2].controls[0].controls[1].controls[0].value,
                         "Unsaved draft")
        self.assertTrue(reopened.content.content.controls[2].controls[0].controls[1].controls[1].value)
        self.assertFalse(reopened.actions[0].controls[2].disabled)
        name_field.value = original_name
        name_field.on_change(None)
        self.assertTrue(reopened.actions[0].controls[2].disabled)
        name_field.value = "Unsaved draft"
        name_field.on_change(None)
        self.assertFalse(reopened.actions[0].controls[2].disabled)
        reopened.actions[0].controls[1].on_click(None)
        self.assertEqual(reopened.title.value, "Discard unsaved edits?")
        self.assertIs(reopened.title, title)
        self.assertIs(reopened.content, content)
        self.assertIs(reopened.actions[0], actions)
        reopened.actions[0].controls[0].on_click(None)
        self.assertEqual(reopened.title.value, "Edit metadata: TEST")
        reopened.actions[0].controls[1].on_click(None)
        reopened.actions[0].controls[1].on_click(None)
        page.close.assert_called_once_with(reopened)
        self.assertIn(reopened, page.overlay)
        reopened.on_dismiss(None)
        self.assertNotIn(selector, page.overlay)

    def test_metadata_editor_closes_one_modal_after_native_dismissal(self):
        grip_gui.run_commands(grip_gui.build_commands(self.values, "inventory"), False, "")
        page = MagicMock()
        page.overlay = []
        page.open.side_effect = lambda dialog: page.overlay.append(dialog)
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        page.add.call_args.args[0].controls[6].controls[-2].on_click(None)
        dialog = page.open.call_args.args[0]
        _, projects, _ = dialog.content.content.controls
        projects.controls[0].on_click(None)
        self.assertEqual(page.open.call_count, 1)
        self.assertFalse(page.close.called)
        dialog.actions[0].controls[1].on_click(None)
        page.close.assert_called_once_with(dialog)
        self.assertIn(dialog, page.overlay)
        dialog.on_dismiss(None)
        self.assertNotIn(dialog, page.overlay)

    def test_metadata_dialog_uses_flet_transport_until_dismissed(self):
        (self.scan / "TEST" / "GRIP.yml").write_text('display_name: "Declared"\n')
        grip_gui.run_commands(grip_gui.build_commands(self.values, "inventory"), False, "")
        connection = MagicMock()
        ids = count(1)
        sent = []

        def send_commands(_session, commands):
            sent.append(commands)
            return SimpleNamespace(results=[
                " ".join(str(next(ids)) for _ in command.commands)
                for command in commands if command.name == "add"
            ])

        connection.send_commands.side_effect = send_commands
        loop = asyncio.new_event_loop()
        self.addCleanup(loop.close)
        page = grip_gui.ft.Page(connection, "test", loop)
        with patch.object(page, "run_task"), patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
            page.controls[0].controls[6].controls[-2].on_click(None)
            dialog = page.overlay[-1]
            _, projects, _ = dialog.content.content.controls
            title_id, content_id, actions_id = dialog.title.uid, dialog.content.uid, dialog.actions[0].uid
            projects.controls[0].on_click(None)
            self.assertEqual((dialog.title.uid, dialog.content.uid, dialog.actions[0].uid),
                             (title_id, content_id, actions_id))
            field, checkbox = dialog.content.content.controls[2].controls[0].controls[1].controls
            self.assertEqual(field.color, grip_gui.DECLARED_BLUE)
            field.value = "Saved name"
            field.on_change(None)
            self.assertEqual(field.color, "#000000")
            sent.clear()
            dialog.actions[0].controls[2].on_click(None)
            task, *args = page.run_task.call_args.args
            asyncio.run(task(*args))
            self.assertEqual(field.color, grip_gui.SAVED_RED)
            self.assertTrue(any(command.name == "set" and command.attrs.get("color") == grip_gui.SAVED_RED
                                for batch in sent for command in batch))
            sent.clear()
            dialog.actions[0].controls[0].on_click(None)
            self.assertEqual(projects.controls[0].title.color, grip_gui.SAVED_RED)
            self.assertTrue(any(child.attrs.get("color") == grip_gui.SAVED_RED
                                for batch in sent for command in batch for child in command.commands))
            sent.clear()
            dialog.actions[0].controls[0].on_click(None)
            self.assertIn(dialog, page.overlay)
            self.assertTrue(any(command.name == "set" and command.attrs.get("open") == "false"
                                for batch in sent for command in batch))
            self.assertFalse(any(command.name == "remove" and dialog.uid in command.values
                                 for batch in sent for command in batch))
            dialog.on_dismiss(None)
            self.assertNotIn(dialog, page.overlay)
            page.controls[0].controls[6].controls[-2].on_click(None)
            chooser = page.overlay[-1]
            _, projects, _ = chooser.content.content.controls
            projects.controls[0].on_click(None)
            field = chooser.content.content.controls[2].controls[0].controls[1].controls[0]
            field.value = "Unsaved"
            chooser.actions[0].controls[1].on_click(None)
            self.assertEqual(chooser.title.value, "Discard unsaved edits?")
            chooser.actions[0].controls[0].on_click(None)
            chooser.actions[0].controls[0].on_click(None)
            projects.controls[0].on_click(None)
            self.assertEqual(chooser.content.content.controls[2].controls[0].controls[1].controls[0].value,
                             "Unsaved")
            chooser.actions[0].controls[1].on_click(None)
            chooser.actions[0].controls[1].on_click(None)
            self.assertIn(chooser, page.overlay)
            chooser.on_dismiss(None)
            self.assertNotIn(chooser, page.overlay)
            page.controls[0].controls[6].controls[-2].on_click(None)
            chooser = page.overlay[-1]
            chooser.actions[0].controls[0].on_click(None)
            self.assertIn(chooser, page.overlay)
            chooser.on_dismiss(None)
            self.assertNotIn(chooser, page.overlay)

    def test_metadata_editor_rejects_mismatched_inventory_root(self):
        page = MagicMock()
        grip_gui.run_commands(grip_gui.build_commands(self.values, "inventory"), False, "")
        other = self.root / "other"
        other.mkdir()
        with patch.object(grip_gui, "load_settings", return_value={**self.values, "scan_dir": str(other)}):
            grip_gui.app(page)
        column = page.add.call_args.args[0]
        column.controls[6].controls[-2].on_click(None)
        self.assertIn("different scan directory", column.controls[9].content.value)
        page.open.assert_not_called()

    def test_inventory_button_updates_when_report_changes_externally(self):
        page = MagicMock()
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        watcher = page.run_task.call_args.args[0]
        view_button = page.add.call_args.args[0].controls[6].controls[-1]
        self.assertTrue(view_button.disabled)
        (self.root / "inventory.md").write_text("# Inventory\n", encoding="utf-8")
        with patch.object(grip_gui.asyncio, "sleep", new=AsyncMock(side_effect=[None, asyncio.CancelledError()])):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(watcher())
        self.assertFalse(view_button.disabled)

    def test_logo_is_displayed_from_the_configured_assets_directory(self):
        page = MagicMock()
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        logo = page.add.call_args.args[0].controls[0].content.controls[0]
        self.assertTrue((grip_gui.ASSETS_DIR / logo.src).is_file())
        with patch.object(grip_gui.ft, "app") as launch:
            grip_gui.main()
        self.assertEqual(launch.call_args.kwargs["assets_dir"], str(grip_gui.ASSETS_DIR))

    def test_green_theme_keeps_body_text_black_and_disabled_controls_distinct(self):
        page = MagicMock()
        with patch.object(grip_gui, "load_settings", return_value=self.values):
            grip_gui.app(page)
        column = page.add.call_args.args[0]
        header = column.controls[0]
        title, subtitle = header.content.controls[1].controls
        self.assertEqual(page.theme.color_scheme_seed, "#135731")
        self.assertEqual((title.color, subtitle.color), ("#135731", "#135731"))
        self.assertEqual(column.controls[8].title.color, "#135731")
        self.assertEqual(header.bgcolor, "#E8F2E3")
        self.assertEqual(column.controls[3].color, "#000000")
        self.assertEqual(column.controls[11].color, "#000000")
        buttons = column.controls[6].controls
        for button in buttons:
            self.assertEqual(button.style.bgcolor[grip_gui.ft.ControlState.DEFAULT], "#E8F2E3")
            self.assertNotEqual(button.style.bgcolor[grip_gui.ft.ControlState.DISABLED], "#E8F2E3")
        self.assertTrue(buttons[-1].disabled)

    def test_failed_command_is_reported(self):
        with self.assertRaisesRegex(RuntimeError, "deliberate failure"):
            grip_gui.run_commands(
                [[grip_gui.sys.executable, "-c", "import sys; sys.exit('deliberate failure')"]],
                False, self.values["poster_output"],
            )

    @unittest.skipUnless(os.environ.get("GRIP_PACKAGED_APP"), "packaged app path not supplied")
    def test_packaged_app_runs_all_local_workflows(self):
        executable = Path(os.environ["GRIP_PACKAGED_APP"]).resolve()
        (self.scan / "TEST" / "GRIP.yml").write_text(
            'display_name: "Test Application"\nbanner: "CUSTOM"\n'
            'homepage: "https://test.example.org/"\nstatus: "active"\npurpose: "hybrid"\n',
            encoding="utf-8",
        )
        (self.scan / "TEST" / "main.py").write_text("import flet\n", encoding="utf-8")
        home = self.root / "home"
        (home / "Desktop").mkdir(parents=True)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        opener = bin_dir / "open"
        opener.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        opener.chmod(0o755)
        env = {"HOME": str(home), "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
        with patch.object(grip_gui, "FROZEN", True), \
             patch.object(grip_gui.sys, "executable", str(executable)), \
             patch.dict(os.environ, env):
            commands = grip_gui.build_commands(self.values, "viewer")
            streamed = []
            output = grip_gui.run_commands(commands, False, self.values["poster_output"], streamed.append)
        self.assertIn("Scanning: TEST\n", streamed)
        self.assertIn("Created viewer:", output)
        self.assertTrue((self.root / "inventory.md").is_file())
        inventory = (self.root / "inventory.md").read_text()
        self.assertEqual(grip_gui.read_project_fields(self.root / "inventory.md")[0]["Purpose"], "hybrid")
        poster = (self.root / "poster.html").read_text()
        self.assertIn("Local test description", poster)
        for value in ("Test Application", "CUSTOM", "https://test.example.org/", "active"):
            self.assertIn(value, inventory)
            self.assertIn(value, poster)
        shortcut = home / "Desktop" / "GRIP-Poster-Reference.html"
        self.assertEqual(shortcut.resolve(), (self.root / "poster-Side-by-Side.html").resolve())

    def test_packaged_relative_paths_use_writable_data_directory(self):
        with patch.object(grip_gui, "FROZEN", True), patch.object(grip_gui, "OUTPUT_DIR", self.root):
            self.assertEqual(grip_gui.resolve_path("poster.html"), (self.root / "poster.html").resolve())


if __name__ == "__main__":
    unittest.main()
