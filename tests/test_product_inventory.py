import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import generate_product_inventory as inventory


ROOT = Path(__file__).resolve().parents[1]


class ProductInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name)
        self.archive = self.workspace / ".out-of-the-way"
        self.archive.mkdir()

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, path, stamp):
        env = dict(
            os.environ, GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp,
            GIT_AUTHOR_NAME="GRIP Test", GIT_AUTHOR_EMAIL="test@example.org",
            GIT_COMMITTER_NAME="GRIP Test", GIT_COMMITTER_EMAIL="test@example.org",
        )
        for command in (
            ("init", "-q"),
            ("add", "."),
            ("-c", "commit.gpgsign=false", "commit", "-qm", "Fixture"),
            ("remote", "add", "origin", "https://github.com/example/site.git"),
        ):
            subprocess.run(["git", "-C", str(path), *command], env=env, check=True)

    def test_timestamps_use_central_time_across_daylight_saving_changes(self):
        project = inventory.Project("Example", date_source="Git HEAD commit")
        for utc, expected in (
            ("2025-03-09T07:59:00+00:00", "2025-03-09 01:59:00 CST"),
            ("2025-03-09T08:00:00+00:00", "2025-03-09 03:00:00 CDT"),
            ("2025-11-02T06:30:00+00:00", "2025-11-02 01:30:00 CDT"),
            ("2025-11-02T07:30:00+00:00", "2025-11-02 01:30:00 CST"),
        ):
            with self.subTest(utc=utc):
                project.updated = datetime.fromisoformat(utc).astimezone(timezone.utc)
                self.assertEqual(inventory.updated(project), f"{expected} (Git HEAD commit)")
        self.assertRegex(inventory.render([]), r"Generated: \d{4}-\d\d-\d\d \d\d:\d\d:\d\d C[SD]T")

    def test_archive_is_only_a_container_and_shared_products_are_ranked(self):
        old = self.archive / "Old"
        new = self.workspace / "New"
        self.write(self.archive / "GRIP.yml", "homepage: https://unrelated.example.org/\n")
        self.write(old / "hugo-site/config/_default/hugo.yaml", "baseURL: http://SITE.example.org/gallery\n")
        self.write(old / "main.py", 'import flet as ft\nAPP_TITLE = "Gallery Tool"\n')
        self.write(new / "GRIP.yml", 'homepage: "https://site.example.org/gallery/"\n'
                                      'display_name: "Gallery Tool"\nbanner: "NEW"\n')
        self.write(new / "main.py", "import flet\n")
        self.commit(old, "2025-02-03T09:00:00-06:00")
        self.commit(new, "2025-10-02T23:00:00-05:00")
        self.write(new / "GRIP.yml", (new / "GRIP.yml").read_text() + 'status: "active"\n')
        (self.archive / "Unreachable").symlink_to(self.workspace / "not-mounted", target_is_directory=True)

        projects = inventory.scan(self.workspace)
        self.assertEqual([p.path for p in projects], ["New", ".out-of-the-way/Old", ".out-of-the-way/Unreachable"])
        report = inventory.render(projects)
        for kind, label in (("Website", "site.example.org/gallery"), ("App", "Gallery Tool"),
                            ("GitHub origin", "example/site")):
            rows = [line for line in report.splitlines() if line.startswith(f"| {kind} |") and label in line]
            self.assertEqual(len(rows), 2)
            self.assertIn("| New | 2025-10-02 23:00:00 CDT (Git HEAD commit) | Newest |", rows[0])
            self.assertIn("| .out-of-the-way/Old | 2025-02-03 09:00:00 CST (Git HEAD commit) | Older |", rows[1])
        self.assertIn("GRIP.yml; declared active; Tracked edits not included in commit date", report)
        self.assertIn("Symbolic link; target not inspected | Unknown", report)
        self.assertNotIn("unrelated.example.org", report)

    def test_remotes_show_all_destinations_without_url_credentials(self):
        project = self.archive / "Project"
        self.write(project / "README.md", "Local notes")
        self.commit(project, "2025-02-03T09:00:00-06:00")
        for command in (
            ("remote", "set-url", "origin", "https://credential:secret@github.com/example/site.git?token=hidden#private"),
            ("remote", "set-url", "--push", "origin", "git@github.com:example/publisher.git"),
            ("remote", "set-url", "--add", "--push", "origin", "ssh://git@mirror.example.org/example/site.git"),
            ("remote", "add", "upstream", "https://git.example.org/team/site.git"),
            ("config", "remote.placeholder.fetch", "+refs/heads/*:refs/remotes/placeholder/*"),
        ):
            subprocess.run(["git", "-C", str(project), *command], check=True)
        no_remote = self.workspace / "Local"
        no_remote.mkdir()
        subprocess.run(["git", "-C", str(no_remote), "init", "-q"], check=True)

        projects = inventory.scan(self.workspace)
        self.assertEqual(projects[1].repo, "example/site")
        report = inventory.render(projects)
        self.assertIn("origin: https://github.com/example/site.git (fetch)", report)
        self.assertIn("origin: git@github.com:example/publisher.git (push)", report)
        self.assertIn("origin: ssh://git@mirror.example.org/example/site.git (push)", report)
        self.assertIn("upstream: https://git.example.org/team/site.git (fetch/push)", report)
        self.assertIn("placeholder: no URL configured", report)
        self.assertRegex(report, r"\| Local \|[^\n]+\| None configured \|")
        for secret in ("credential", "secret", "token=hidden", "#private"):
            self.assertNotIn(secret, report)

    def test_distinct_site_paths_and_many_apps_from_one_project(self):
        project = self.workspace / "Family"
        self.write(project / "_config.yml", 'url: "https://family.example.org"\nbaseurl: "/history"\n')
        self.write(project / "website/static/CNAME", "family.example.org\n")
        for app in ("Photo", "Notes"):
            self.write(project / f"Family.xcodeproj/xcshareddata/xcschemes/{app}.xcscheme",
                       f'<BuildableReference BuildableName="{app}.app"/>')
        self.write(project / "README.md", "See the docs at https://docs.example.org/.\n")
        products = inventory.scan(self.workspace)[0].products
        self.assertEqual({p.url for p in products if p.kind == "Website"},
                         {"https://family.example.org/history", "https://family.example.org/"})
        self.assertEqual({p.name for p in products if p.kind == "App"}, {"Notes", "Photo"})

    def test_cli_refreshes_report_and_keeps_unpublished_projects_visible(self):
        site = self.workspace / "Preview"
        self.write(site / "hugo.toml", '# baseURL = "https://old.example.org/"\n')
        self.write(site / "README.md", "The website is not live yet: https://old.example.org/\n")
        source = self.workspace / "Notes/plan.txt"
        self.write(source, "A design only")
        os.utime(source, (1710000000, 1710000000))
        output = self.workspace / "inventory.md"
        command = [sys.executable, str(ROOT / "generate_product_inventory.py"), "--scan-dir",
                   str(self.workspace), "--output", str(output)]
        subprocess.run(command, check=True, capture_output=True)
        first = output.read_text()
        self.assertIn("hugo.toml; no deployment URL found", first)
        self.assertNotIn("| https://old.example.org/ |", first)
        self.assertIn("No product detected | 2024-03-09 10:00:00 CST (File mtime)", first)
        self.write(site / "README.md", "| https://current.example.org/ | `main` deployed to Azure |\n")
        subprocess.run(command, check=True, capture_output=True)
        latest = output.read_text()
        self.assertIn("https://current.example.org/ | Deployment documented in README", latest)
        self.assertNotIn("no deployment URL found", latest)

    def test_cli_progress_reports_each_project_before_completion(self):
        self.write(self.workspace / "Project" / "README.md", "Project notes")
        self.write(self.archive / "Older" / "README.md", "Archived notes")
        output = self.workspace / "inventory.md"
        result = subprocess.run(
            [sys.executable, str(ROOT / "generate_product_inventory.py"),
             "--scan-dir", str(self.workspace), "--output", str(output), "--progress"],
            check=True, capture_output=True, text=True,
        )
        self.assertEqual(result.stdout.splitlines(), [
            "Scanning: Project", "Scanning: .out-of-the-way/Older",
            f"Wrote 2 workspace entries to {output}",
        ])

    def test_deployment_docs_beat_stale_cnames_and_exclude_referenced_sites(self):
        site = self.workspace / "NewSite"
        self.write(site / "site/static/CNAME", "old.example.org")
        self.write(site / "dist/CNAME", "old.example.org")
        self.write(site / "README.md", "The production site at `https://new.example.org` is hosted on Amplify.\n")
        docs = self.workspace / "Analytics"
        self.write(docs / "README.md", "NewSite's production URL is `https://new.example.org`.\n")
        report = inventory.render(inventory.scan(self.workspace))
        self.assertIn("Analytics | — | — | — | No product detected", report)
        self.assertIn("NewSite | Website | NewSite | https://new.example.org/", report)
        self.assertNotIn("old.example.org", report)

    def test_launcher_refreshes_inventory_in_every_mode(self):
        home = self.workspace / "home"
        script_dir = self.workspace / "scripts"
        script_dir.mkdir()
        for script in ("run.sh", "generate_product_inventory.py", "grip_version.py", "VERSION.md"):
            shutil.copyfile(ROOT / script, script_dir / script)
        for script in ("generate-github-local-apps-poster.py", "display-poster-side-by-side.py"):
            self.write(script_dir / script, "")
        opener = script_dir / "open"
        self.write(opener, "#!/bin/sh\nexit 0\n")
        opener.chmod(0o755)
        env = dict(os.environ, HOME=str(home), PATH=f"{script_dir}{os.pathsep}{os.environ['PATH']}")
        output = script_dir / inventory.OUTPUT

        for index, args in enumerate((["poster"], ["desktop"], ["inventory"])):
            self.write(home / f"GitHub/Project-{index}/GRIP.yml", f"display_name: Tool-{index}\n")
            self.write(home / f"GitHub/Project-{index}/main.py", "import flet\n")
            subprocess.run(["bash", str(script_dir / "run.sh"), *args], env=env,
                           check=True, capture_output=True)
            self.assertIn(f"| Project-{index} | App | Tool-{index} |", output.read_text())

    def test_launcher_defaults_to_gui(self):
        script_dir = self.workspace / "scripts"
        script_dir.mkdir()
        shutil.copyfile(ROOT / "run.sh", script_dir / "run.sh")
        python = script_dir / ".venv/bin/python"
        self.write(python, '#!/bin/sh\nprintf "%s\\n" "$1"\n')
        python.chmod(0o755)
        result = subprocess.run(["bash", str(script_dir / "run.sh")],
                                check=True, capture_output=True, text=True)
        self.assertEqual(result.stdout.strip(), str(script_dir / "grip_gui.py"))

    def test_launcher_uses_built_app_when_available(self):
        script_dir = self.workspace / "scripts"
        script_dir.mkdir()
        shutil.copyfile(ROOT / "run.sh", script_dir / "run.sh")
        (script_dir / "dist/GRIP.app").mkdir(parents=True)
        opener = script_dir / "open"
        self.write(opener, '#!/bin/sh\nprintf "%s\\n" "$@"\n')
        opener.chmod(0o755)
        env = dict(os.environ, PATH=f"{script_dir}{os.pathsep}{os.environ['PATH']}")
        result = subprocess.run(["bash", str(script_dir / "run.sh")], env=env,
                                check=True, capture_output=True, text=True)
        self.assertEqual(result.stdout.splitlines(), ["-n", "-W", str(script_dir / "dist/GRIP.app")])

    def test_version_file_drives_commands_and_generated_reports(self):
        scripts = self.workspace / "scripts"
        scripts.mkdir()
        for name in ("run.sh", "grip_version.py", "generate_product_inventory.py",
                     "generate-github-local-apps-poster.py", "display-poster-side-by-side.py"):
            shutil.copyfile(ROOT / name, scripts / name)
        self.write(scripts / "VERSION.md", "2.4\n")
        for command in (
            ["bash", str(scripts / "run.sh"), "--version"],
            *([sys.executable, str(scripts / name), "--version"] for name in (
                "generate_product_inventory.py", "generate-github-local-apps-poster.py",
                "display-poster-side-by-side.py",
            )),
        ):
            result = subprocess.run(command, check=True, capture_output=True, text=True)
            self.assertEqual(result.stdout.strip(), "GRIP v2.4")

        repo = self.workspace / "repos" / "TEST"
        (repo / ".git").mkdir(parents=True)
        self.write(repo / "README.md", "# TEST\n\nA local test.\n")
        product_output = self.workspace / "inventory.md"
        poster_output = self.workspace / "poster.html"
        subprocess.run(
            [sys.executable, str(scripts / "generate_product_inventory.py"), "--scan-dir", str(repo.parent),
             "--output", str(product_output)], check=True, capture_output=True, text=True,
        )
        subprocess.run(
            [sys.executable, str(scripts / "generate-github-local-apps-poster.py"), "--inventory",
             str(product_output), "--output", str(poster_output)], check=True, capture_output=True, text=True,
        )
        for output in (product_output, poster_output):
            self.assertIn("GRIP v2.4", output.read_text(encoding="utf-8"))

    def test_declared_fields_override_harvested_and_legacy_app_is_ignored(self):
        project = self.workspace / "TEST"
        self.write(project / "GRIP.yml",
                   'display_name: "Declared Name"\nbanner: "CUSTOM"\n'
                   'description: "Explicit description"\nhomepage: "https://current.example.org/"\n'
                   'app: "Obsolete Name"\n')
        self.write(project / "README.md", "# TEST - Test Example Software Tool\n\nHarvested description.\n")
        self.write(project / "main.py", 'import flet\nAPP_TITLE = "Harvested Name"\n')
        self.write(project / "hugo.toml", 'baseURL = "https://other.example.org/"\n')
        result = inventory.inspect(project, "TEST")
        self.assertEqual((result.display_name, result.banner, result.description),
                         ("Declared Name", "CUSTOM", "Explicit description"))
        self.assertEqual([(p.kind, p.name, p.url) for p in result.products], [
            ("Website", "Declared Name", "https://current.example.org/"),
            ("App", "Declared Name", ""),
        ])
        self.assertNotIn("Obsolete Name", inventory.render([result]))

    def test_metadata_uses_new_filename_and_does_not_change_old_file(self):
        project = self.workspace / "TEST"
        self.write(project / ".grip.yml", 'display_name: "Old filename"\n')
        self.assertNotEqual(inventory.inspect(project, "TEST").display_name, "Old filename")
        self.write(project / "GRIP.yml", 'display_name: "New filename"\n')
        self.assertEqual(inventory.inspect(project, "TEST").display_name, "New filename")
        inventory.save_metadata_field(self.workspace, "TEST", "display_name", "Updated")
        self.assertEqual(inventory.setting((project / "GRIP.yml").read_text(), "display_name"), "Updated")
        self.assertEqual((project / ".grip.yml").read_text(), 'display_name: "Old filename"\n')

    def test_metadata_does_not_declare_an_app_and_default_banner_is_directory(self):
        project = self.workspace / "SITE"
        self.write(project / "GRIP.yml", 'display_name: "Site Name"\napp: "Ignored"\n')
        result = inventory.inspect(project, "SITE")
        self.assertEqual(result.banner, "SITE")
        self.assertEqual(result.display_name, "Site Name")
        self.assertEqual(result.products, [])

    def test_purpose_vocabulary_round_trips_through_metadata_and_inventory(self):
        project = self.workspace / "TEST"
        project.mkdir()
        report = self.workspace / "inventory.md"
        for purpose in ("app", "r&d", "website", "hybrid", ""):
            with self.subTest(purpose=purpose):
                inventory.save_metadata_field(self.workspace, "TEST", "purpose", purpose)
                result = inventory.inspect(project, "TEST")
                self.assertEqual(result.purpose, purpose)
                self.assertEqual(result.products, [])
                report.write_text(inventory.render([result], self.workspace), encoding="utf-8")
                self.assertEqual(inventory.read_project_fields(report)[0]["Purpose"], purpose)
                self.assertEqual(inventory.read_metadata_sources(report).get("TEST", {}).get("Purpose", ""),
                                 purpose)
                if purpose == "r&d":
                    self.assertIn("| r&amp;d |", report.read_text())

    def test_invalid_purpose_is_rejected_when_reading_and_saving(self):
        project = self.workspace / "TEST"
        config = project / "GRIP.yml"
        for purpose in ("other", "App", "research", "app, website"):
            with self.subTest(purpose=purpose):
                original = f'purpose: "{purpose}"\n'
                self.write(config, original)
                with self.assertRaisesRegex(ValueError, "[Pp]urpose"):
                    inventory.inspect(project, "TEST")
                with self.assertRaisesRegex(ValueError, "[Pp]urpose"):
                    inventory.save_metadata_fields(
                        self.workspace, "TEST", {"display_name": "Unsaved", "purpose": purpose},
                    )
                self.assertEqual(config.read_text(), original)
        report = self.workspace / "inventory.md"
        report.write_text(inventory.render([
            inventory.Project("TEST", purpose="app"),
        ]).replace("| app |", "| other |"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "[Pp]urpose"):
            inventory.read_project_fields(report)

    def test_inventory_without_purpose_column_remains_readable(self):
        report = self.workspace / "inventory.md"
        report.write_text(
            "## Project metadata\n\n"
            "| Project | Display name | Banner | Description | Homepage | Status | Poster |\n"
            "| --- | --- | --- | --- | --- | --- | --- |\n"
            "| TEST | Test | TEST | Description |  | active | Yes |\n\n"
            "## Shared products and checkouts\n",
            encoding="utf-8",
        )
        self.assertEqual(inventory.read_poster_fields(report)[0], {
            "Project": "TEST", "Display name": "Test", "Banner": "TEST", "Description": "Description",
            "Homepage": "", "Status": "active", "Purpose": "", "Poster": "Yes",
        })

    def test_report_records_only_effective_declared_metadata_sources(self):
        project = self.workspace / "TEST--APP"
        self.write(project / "GRIP.yml",
                   'display_name: "Declared"\nbanner: ""\ndescription: "Config description"\n'
                   'homepage: "https://user:secret@example.org/"\nstatus: "active"\n')
        self.write(project / "README.md", "# TEST\n\nFallback description.\n")
        report = self.workspace / "inventory.md"
        report.write_text(inventory.render(inventory.scan(self.workspace)), encoding="utf-8")
        self.assertEqual(inventory.read_metadata_sources(report), {"TEST--APP": {
            "Display name": "Declared", "Description": "Config description", "Status": "active",
        }})
        self.assertNotIn("TEST--APP", next(
            line for line in report.read_text().splitlines() if line.startswith("<!-- GRIP metadata sources:")
        ))
        report.write_text("# Old inventory\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "regenerate"):
            inventory.read_metadata_sources(report)

    def test_saving_metadata_preserves_other_fields_and_round_trips_quotes(self):
        project = self.workspace / "TEST"
        self.write(project / "GRIP.yml",
                   '# Existing comment\ndisplay_name: "Old" # Keep this\ncustom: value\n')
        value = 'A "quoted" name \\ and apostrophe\'s'
        inventory.save_metadata_field(self.workspace, "TEST", "display_name", value)
        content = (project / "GRIP.yml").read_text(encoding="utf-8")
        self.assertIn("# Existing comment", content)
        self.assertIn("# Keep this", content)
        self.assertIn("custom: value", content)
        self.assertEqual(inventory.setting(content, "display_name"), value)
        inventory.save_metadata_field(self.workspace, "TEST", "banner", "TEST")
        self.assertEqual(inventory.setting((project / "GRIP.yml").read_text(), "banner"), "TEST")
        (project / "GRIP.yml").write_bytes(b'display_name: "Old" # note\r\ncustom: value\r\n')
        inventory.save_metadata_field(self.workspace, "TEST", "display_name", "New")
        inventory.save_metadata_field(self.workspace, "TEST", "banner", "TEST")
        self.assertEqual((project / "GRIP.yml").read_bytes(),
                         b'display_name: "New" # note\r\ncustom: value\r\nbanner: "TEST"\r\n')

    def test_metadata_batch_save_writes_together_and_preserves_unselected_content(self):
        project = self.workspace / "TEST"
        self.write(project / "GRIP.yml",
                   '# Existing comment\ndisplay_name: "Old" # Keep this\ncustom: value\n')
        inventory.save_metadata_fields(self.workspace, "TEST", {
            "display_name": 'A "quoted" name', "banner": "NEW", "description": "",
        })
        self.assertEqual((project / "GRIP.yml").read_text(),
                         '# Existing comment\ndisplay_name: "A \\"quoted\\" name" # Keep this\n'
                         'custom: value\nbanner: "NEW"\ndescription: ""\n')

    def test_metadata_batch_save_does_not_write_any_fields_on_error(self):
        project = self.workspace / "TEST"
        original = 'display_name: "Old"\nbanner: one\nbanner: two\n'
        self.write(project / "GRIP.yml", original)
        for invalid in (
            {"homepage": "not a URL"}, {"banner": "NEW"}, {"description": "multiple\nlines"},
            {"unsupported": "value"},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                inventory.save_metadata_fields(self.workspace, "TEST", {"display_name": "New", **invalid})
            self.assertEqual((project / "GRIP.yml").read_text(), original)
        (project / "GRIP.yml").unlink()
        with self.assertRaises(ValueError):
            inventory.save_metadata_fields(self.workspace, "TEST",
                                           {"banner": "NEW", "homepage": "not a URL"})
        self.assertFalse((project / "GRIP.yml").exists())

    def test_metadata_save_rejects_unsafe_paths_and_invalid_values(self):
        project = self.workspace / "TEST"
        project.mkdir()
        (self.workspace / "LINK").symlink_to(project, target_is_directory=True)
        for path in ("../outside", "LINK", ".out-of-the-way/../TEST"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                inventory.save_metadata_field(self.workspace, path, "banner", "X")
        with self.assertRaises(ValueError):
            inventory.save_metadata_field(self.workspace, "TEST", "homepage", "https://u:pw@example.org")
        with self.assertRaises(ValueError):
            inventory.save_metadata_field(self.workspace, "TEST", "description", "multiple\nlines")
        self.write(project / "GRIP.yml", "banner: one\nbanner: two\n")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            inventory.save_metadata_field(self.workspace, "TEST", "banner", "THREE")
        self.assertEqual((project / "GRIP.yml").read_text(), "banner: one\nbanner: two\n")
        (project / "GRIP.yml").unlink()
        other_file = self.workspace / "external.yml"
        other_file.write_text('banner: "outside"\n')
        (project / "GRIP.yml").symlink_to(other_file)
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            inventory.save_metadata_field(self.workspace, "TEST", "banner", "THREE")
        self.assertEqual(other_file.read_text(), 'banner: "outside"\n')


if __name__ == "__main__":
    unittest.main()
