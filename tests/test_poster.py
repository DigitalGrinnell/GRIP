import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo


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
    def test_synthetic_inventory_and_expansions(self):
        repos = poster.parse_inventory(ROOT / "examples/Sample-Inventory.md")
        self.assertEqual([repo["name"] for repo in repos], ["DEMO", "TEST"])
        self.assertEqual(
            poster.resolve_full_name(repos[0]),
            "Digital Exhibit Metadata Organizer",
        )
        self.assertEqual(
            poster.extract_full_name(
                "GRIP", "# GRIP — GitHub Repository Inventory and Posters",
                anchored=False, validate=True,
            ),
            "GitHub Repository Inventory and Posters",
        )

    def test_screen_instructions_and_timestamped_footer(self):
        output = poster.build_html([], "Example", 5)
        self.assertIn('<aside class="screen-only"', output)
        self.assertIn("For a poster of local clones only, run", output)
        self.assertIn("python3 github_repo_inventory.py Digital-Grinnell", output)
        self.assertIn("is the GitHub user or organization whose repositories", output)
        self.assertIn("python3 generate-github-local-apps-poster.py", output)
        self.assertIn(".screen-only { display: none !important; }", output)
        self.assertIn('<footer class="production-footer">', output)
        self.assertIn("https://github.com/DigitalGrinnell/GRIP", output)
        self.assertIn("https://github.com/DigitalGrinnell/GRIP", output)
        self.assertIn("GRIP#produce-a-new-poster", output)
        self.assertIn("DigitalGrinnell?tab=repositories", output)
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

    def test_default_inventory_matches_organization_name(self):
        with patch.object(sys, "argv", [str(SCRIPT)]):
            self.assertEqual(
                poster.parse_args().inventory,
                "DigitalGrinnell-Repository-Inventory.md",
            )

    def test_script_data_and_title_are_safe_and_preserved(self):
        title = 'A "Quote" & </script> __PER_PAGE__'
        output = poster.build_html(
            [{"name": "TEST", "description": "</script><script>bad()</script>"}],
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
            output = Path(directory) / "poster.html"
            result = subprocess.run(
                [
                    sys.executable, str(SCRIPT),
                    "--scan-dir", str(ROOT / "examples"),
                    "--inventory", str(ROOT / "examples/Sample-Inventory.md"),
                    "--output", str(output),
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Found 2 acronym repos", result.stdout)
            html = output.read_text(encoding="utf-8")
            self.assertIn("Digital Exhibit Metadata Organizer", html)
            self.assertIn("production-footer", html)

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
