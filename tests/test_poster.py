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
            poster.resolve_full_name({
                "name": "DEMO",
                "description": "DEMO - Digital Exhibit Metadata Organizer.",
            }),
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

    def test_default_poster_uses_only_local_readmes_without_github(self):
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
            (folder / "DigitalGrinnell-Repository-Inventory.md").write_text(
                (ROOT / "examples/Sample-Inventory.md").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            gh = folder / "gh"
            marker = folder / "gh-called"
            gh.write_text(f"#!/bin/sh\necho called > '{marker}'\n", encoding="utf-8")
            gh.chmod(0o755)
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--scan-dir", str(folder / "repos")],
                cwd=folder, env={**os.environ, "PATH": str(folder)},
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Found 1 acronym repos", result.stdout)
            output = (folder / "GitHub-Local-Apps-Poster.html").read_text(encoding="utf-8")
            self.assertIn("Local description.", output)
            self.assertNotIn("Digital Exhibit Metadata Organizer", output)
            self.assertFalse(marker.exists())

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
            folder = Path(directory)
            for name, readme in (
                ("DEMO", "# DEMO - Digital Exhibit Metadata Organizer\n\nExample exhibit.\n"),
                ("TEST", "# TEST - Text Extraction and Sorting Tool\n\nExample text.\n"),
            ):
                repo = folder / name
                (repo / ".git").mkdir(parents=True)
                (repo / "README.md").write_text(readme, encoding="utf-8")
            output = folder / "poster.html"
            result = subprocess.run(
                [
                    sys.executable, str(SCRIPT),
                    "--scan-dir", str(folder),
                    "--output", str(output),
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Found 2 acronym repos", result.stdout)
            html = output.read_text(encoding="utf-8")
            self.assertIn("Digital Exhibit Metadata Organizer", html)
            self.assertIn("production-footer", html)

    def test_metadata_drives_poster_and_inventory_without_changing_selection(self):
        import generate_product_inventory as inventory

        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            repo = folder / "TEST"
            (repo / ".git").mkdir(parents=True)
            (repo / "README.md").write_text(
                "# TEST - Test Example Software Tool\n\nLocal description.\n", encoding="utf-8"
            )
            (repo / ".grip.yml").write_text(
                'display_name: "Gallery Site"\napp: "Gallery Tool"\n'
                'homepage: "https://gallery.example.org/path?private=ignored"\nstatus: "active"\n',
                encoding="utf-8",
            )
            other = folder / "Other"
            (other / ".git").mkdir(parents=True)
            (other / ".grip.yml").write_text('app: "Other Tool"\n', encoding="utf-8")

            repos = poster.scan_local_repos(folder)
            self.assertEqual([repo["name"] for repo in repos], ["TEST"])
            output = poster.build_html(repos, "Example", 5)
            match = re.search(r"const BLOCKS = (\[.*?\]);", output, re.S)
            assert match is not None
            block = json.loads(match[1])[0]
            self.assertEqual(block["fullName"], "Gallery Tool")
            self.assertEqual(block["description"], "Local description.")
            self.assertEqual(
                block["metadata"], "Name: Gallery Site | https://gallery.example.org/path | Status: active"
            )
            website, app = inventory.inspect(repo, "TEST").products
            self.assertEqual((website.name, website.url, app.name),
                             ("Gallery Site", "https://gallery.example.org/path", "Gallery Tool"))
            self.assertIn("declared active", website.evidence)

    def test_metadata_fallback_and_invalid_homepage(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "TEST"
            (repo / ".git").mkdir(parents=True)
            (repo / "README.md").write_text(
                "# TEST - Test Example Software Tool\n\nDescription.\n", encoding="utf-8"
            )
            config = repo / ".grip.yml"
            config.write_text(
                'display_name: "Declared Name"\nhomepage: "https://user:secret@example.org/"\n'
                'status: "active"\n', encoding="utf-8"
            )
            repos = poster.scan_local_repos(repo.parent)
            self.assertEqual(poster.resolve_full_name(repos[0]), "Declared Name")
            output = poster.build_html(repos, "Example", 5)
            self.assertNotIn("secret", output)
            match = re.search(r"const BLOCKS = (\[.*?\]);", output, re.S)
            assert match is not None
            self.assertEqual(json.loads(match[1])[0]["metadata"], "")
            config.unlink()
            self.assertEqual(poster.resolve_full_name(poster.scan_local_repos(repo.parent)[0]),
                             "Test Example Software Tool")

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
