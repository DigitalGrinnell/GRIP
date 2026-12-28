import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import generate_product_inventory as inventory


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "generate-github-local-apps-poster.py"
SPEC = importlib.util.spec_from_file_location("poster", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
poster = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(poster)

VIEWER_SCRIPT = ROOT / "display-poster-side-by-side.py"
VIEWER_SPEC = importlib.util.spec_from_file_location("poster_viewer", VIEWER_SCRIPT)
assert VIEWER_SPEC is not None and VIEWER_SPEC.loader is not None
poster_viewer = importlib.util.module_from_spec(VIEWER_SPEC)
VIEWER_SPEC.loader.exec_module(poster_viewer)


class PosterTests(unittest.TestCase):
    def test_acronym_expansions(self):
        self.assertEqual(
            inventory.extract_full_name("DEMO", "DEMO - Digital Exhibit Metadata Organizer."),
            "Digital Exhibit Metadata Organizer",
        )
        self.assertEqual(
            inventory.extract_full_name("GRIP", "# GRIP — GitHub Repository Inventory and Posters"),
            "GitHub Repository Inventory and Posters",
        )

    def test_screen_instructions_and_timestamped_footer(self):
        output = poster.build_html([], "Example", 5)
        self.assertIn('<aside class="screen-only"', output)
        self.assertIn("in <code>~/GitHub</code>", output)
        self.assertIn("<code>./run.sh</code>", output)
        self.assertIn("<code>./run.sh poster</code>", output)
        self.assertNotIn("github_repo_inventory.py", output)
        self.assertNotIn("gh auth login", output)
        self.assertIn(".screen-only { display: none !important; }", output)
        self.assertIn('<footer class="production-footer">', output)
        self.assertIn("https://github.com/DigitalGrinnell/GRIP", output)
        self.assertIn("GRIP#produce-a-new-poster", output)
        self.assertNotIn("Digital-Grinnell", output)

    def test_footer_timestamp_uses_central_time(self):
        output = poster.build_html([], "Example", 5)
        match = re.search(r'<time datetime="([^"]+)">([^<]+)</time>', output)
        self.assertIsNotNone(match)
        assert match is not None
        produced = datetime.fromisoformat(match[1])
        central = produced.astimezone(ZoneInfo("America/Chicago"))
        self.assertEqual(produced.utcoffset(), central.utcoffset())
        self.assertEqual(match[2], central.strftime("%Y-%m-%d %H:%M:%S %Z"))
        self.assertNotRegex(output, r"__(?:TITLE|PER_PAGE|PRODUCED_AT|PRODUCED_ISO)__")

    def test_poster_uses_saved_inventory_not_changed_repository(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            repo = folder / "repos" / "TEST"
            (repo / ".git").mkdir(parents=True)
            (repo / ".git" / "config").write_text(
                '[remote "origin"]\nurl = https://github.com/someone/TEST.git\n',
                encoding="utf-8",
            )
            (repo / "README.md").write_text(
                "# TEST - Test Example Software Tool\n\nLocal description.\n",
                encoding="utf-8",
            )
            report = folder / "inventory.md"
            report.write_text(inventory.render(inventory.scan(folder / "repos")), encoding="utf-8")
            report.write_text(report.read_text(encoding="utf-8").replace(
                "Local description.", r"Inventory \| description &amp; text."
            ), encoding="utf-8")
            (repo / "README.md").write_text("# Changed\n\nNew description.\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--inventory", str(report)],
                cwd=folder,
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Found 1 poster-eligible projects", result.stdout)
            output = (folder / "GitHub-Local-Apps-Poster.html").read_text(encoding="utf-8")
            self.assertIn("Inventory | description & text.", output)
            self.assertNotIn("New description.", output)

    def test_script_data_and_title_are_safe_and_preserved(self):
        title = 'A "Quote" & </script> __PER_PAGE__'
        output = poster.build_html(
            [{"Project": "TEST", "Banner": "TEST", "Display name": "",
              "Description": "</script><script>bad()</script>", "Homepage": "", "Status": ""}],
            title, 4,
        )
        self.assertEqual(output.count("</script>"), 1)
        encoded_title = re.search(r"titleEl.textContent = (.+);", output)
        assert encoded_title is not None
        self.assertEqual(json.loads(encoded_title[1]), title)
        self.assertIn("const PER_PAGE = 4;", output)
        self.assertIn("&lt;/script&gt;", output)

    def test_invalid_page_size(self):
        with self.assertRaisesRegex(ValueError, "at least 1"):
            poster.build_html([], "Test", 0)
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--per-page", "0"],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("--per-page must be at least 1", result.stderr)

    def test_cli_generates_standalone_synthetic_poster(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for name, readme in (
                ("DEMO", "# DEMO - Digital Exhibit Metadata Organizer\n\nExample exhibit.\n"),
                ("TEST", "# TEST - Text Extraction and Sorting Tool\n\nExample text.\n"),
            ):
                repo = folder / name
                (repo / ".git").mkdir(parents=True)
                (repo / "README.md").write_text(readme, encoding="utf-8")
            output = folder / "poster.html"
            report = folder / "inventory.md"
            report.write_text(inventory.render(inventory.scan(folder)), encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable, str(SCRIPT),
                    "--inventory", str(report),
                    "--output", str(output),
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Found 2 poster-eligible projects", result.stdout)
            html = output.read_text(encoding="utf-8")
            self.assertIn("Digital Exhibit Metadata Organizer", html)
            self.assertIn("production-footer", html)

    def test_metadata_drives_poster_and_inventory_without_changing_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            repo = folder / "TEST"
            (repo / ".git").mkdir(parents=True)
            (repo / "README.md").write_text(
                "# TEST - Test Example Software Tool\n\nLocal description.\n", encoding="utf-8"
            )
            (repo / "GRIP.yml").write_text(
                'display_name: "Gallery Tool"\nbanner: "CUSTOM"\n'
                'description: "Declared | description & detail"\n'
                'homepage: "https://gallery.example.org/path?private=ignored"\nstatus: "active"\n'
                'purpose: "hybrid"\n',
                encoding="utf-8",
            )
            (repo / "main.py").write_text('import flet\nAPP_TITLE = "Wrong title"\n', encoding="utf-8")
            other = folder / "Other"
            (other / ".git").mkdir(parents=True)
            (other / "GRIP.yml").write_text('banner: "OTHER"\n', encoding="utf-8")
            report = folder / "inventory.md"
            report.write_text(inventory.render(inventory.scan(folder)), encoding="utf-8")
            repos = inventory.read_poster_fields(report)
            self.assertEqual([repo["Project"] for repo in repos], ["TEST"])
            self.assertEqual(repos[0]["Purpose"], "hybrid")
            output = poster.build_html(repos, "Example", 5)
            match = re.search(r"const BLOCKS = (\[.*?\]);", output, re.S)
            assert match is not None
            block = json.loads(match[1])[0]
            self.assertEqual(block["fullName"], "Gallery Tool")
            self.assertEqual(block["acronym"], "CUSTOM")
            self.assertEqual(block["description"], "Declared | description & detail")
            self.assertEqual(block["metadata"], "https://gallery.example.org/path | Status: active")
            website, app = inventory.inspect(repo, "TEST").products
            self.assertEqual((website.name, website.url, app.name),
                             ("Gallery Tool", "https://gallery.example.org/path", "Gallery Tool"))
            self.assertIn("declared active", website.evidence)

    def test_metadata_fallback_and_invalid_homepage(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "TEST"
            (repo / ".git").mkdir(parents=True)
            (repo / "README.md").write_text(
                "# TEST - Test Example Software Tool\n\nDescription.\n", encoding="utf-8"
            )
            config = repo / "GRIP.yml"
            config.write_text(
                'display_name: "Declared Name"\nhomepage: "https://user:secret@example.org/"\n'
                'status: "active"\n', encoding="utf-8"
            )
            report = repo.parent / "inventory.md"
            report.write_text(inventory.render(inventory.scan(repo.parent)), encoding="utf-8")
            repos = inventory.read_poster_fields(report)
            self.assertEqual(repos[0]["Display name"], "Declared Name")
            output = poster.build_html(repos, "Example", 5)
            self.assertNotIn("secret", output)
            match = re.search(r"const BLOCKS = (\[.*?\]);", output, re.S)
            assert match is not None
            self.assertEqual(json.loads(match[1])[0]["metadata"], "")
            config.unlink()
            report.write_text(inventory.render(inventory.scan(repo.parent)), encoding="utf-8")
            fields = inventory.read_poster_fields(report)[0]
            self.assertEqual(fields["Display name"], "Test Example Software Tool")
            self.assertEqual(fields["Banner"], "TEST")

    def test_invalid_or_old_inventory_fails_explicitly(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "inventory.md"
            report.write_text("# Old inventory\n", encoding="utf-8")
            result = subprocess.run([sys.executable, str(SCRIPT), "--inventory", str(report)],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("regenerate the inventory", result.stderr)
            report.write_text(inventory.render([inventory.Project("TEST", banner="TEST", poster=True)])
                              .replace("| TEST |  | TEST", "broken row\n| TEST |  | TEST"), encoding="utf-8")
            result = subprocess.run([sys.executable, str(SCRIPT), "--inventory", str(report)],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("incomplete project metadata", result.stderr)

    def test_side_by_side_viewer_and_desktop_shortcut(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source = folder / "poster.html"
            viewer = folder / "poster-side-by-side.html"
            shortcut = folder / "poster-shortcut.html"
            source.write_text(
                "<html><head><style>body { color: black; }</style></head>"
                "<body><div id=\"sheets\"><div class=\"sheet\"></div></div></body></html>",
                encoding="utf-8",
            )

            poster_viewer.create_viewer(source, viewer)
            result = viewer.read_text(encoding="utf-8")
            self.assertIn("#sheets > .sheet { flex: 0 0 auto; margin: 0; }", result)
            self.assertIn("new ResizeObserver(fitPages)", result)
            self.assertIn("<div class=\"sheet\"></div>", result)

            poster_viewer.create_shortcut(viewer, shortcut)
            self.assertTrue(shortcut.is_symlink())
            self.assertEqual(shortcut.resolve(), viewer.resolve())


if __name__ == "__main__":
    unittest.main()
