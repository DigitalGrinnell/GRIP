import asyncio
import importlib.util
import os
import re
import tempfile
import threading
import unittest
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
        (project_dir / ".grip.yml").write_text(example[1], encoding="utf-8")
        project = generate_product_inventory.inspect(project_dir, "TEST")
        website, app = project.products
        self.assertEqual((website.name, website.url), ("Gallery", "https://gallery.example.org/"))
        self.assertIn("declared active", website.evidence)
        self.assertEqual((app.kind, app.name), ("App", "Gallery Tool"))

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
        (self.scan / "TEST" / ".grip.yml").write_text(
            'display_name: "Test Website"\napp: "Test Application"\n'
            'homepage: "https://test.example.org/"\nstatus: "active"\n', encoding="utf-8"
        )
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
        poster = (self.root / "poster.html").read_text()
        self.assertIn("Local test description", poster)
        for value in ("Test Website", "Test Application", "https://test.example.org/", "active"):
            self.assertIn(value, inventory)
            self.assertIn(value, poster)
        shortcut = home / "Desktop" / "GRIP-Poster-Reference.html"
        self.assertEqual(shortcut.resolve(), (self.root / "poster-Side-by-Side.html").resolve())

    def test_packaged_relative_paths_use_writable_data_directory(self):
        with patch.object(grip_gui, "FROZEN", True), patch.object(grip_gui, "OUTPUT_DIR", self.root):
            self.assertEqual(grip_gui.resolve_path("poster.html"), (self.root / "poster.html").resolve())


if __name__ == "__main__":
    unittest.main()
