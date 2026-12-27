import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_script(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class RepositoryTimestampTests(unittest.TestCase):
    def test_reports_use_central_time_across_daylight_saving_changes(self):
        for name, filename in (
            ("owner_inventory", "github_repo_inventory.py"),
            ("legacy_inventory", "GitHub-Repository-Inventory.py"),
            ("print_inventory", "generate_repository_inventory.py"),
        ):
            module = load_script(name, filename)
            for value, expected in (
                ("2025-03-09T07:59:00Z", "2025-03-09 01:59 CST"),
                ("2025-03-09T08:00:00Z", "2025-03-09 03:00 CDT"),
                ("2025-11-02T06:30:00Z", "2025-11-02 01:30 CDT"),
                ("2025-11-02T07:30:00Z", "2025-11-02 01:30 CST"),
            ):
                with self.subTest(script=filename, value=value):
                    self.assertEqual(module.format_timestamp(value), expected)
            report = (module.render_report("Test", []) if name == "print_inventory"
                      else module.build_markdown("Test", []))
            self.assertRegex(report, r"\d{4}-\d\d-\d\d \d\d:\d\d C[SD]T")
            if name == "owner_inventory":
                self.assertRegex(module.build_print_html("Test", []),
                                 r"\d{4}-\d\d-\d\d \d\d:\d\d C[SD]T")


if __name__ == "__main__":
    unittest.main()
