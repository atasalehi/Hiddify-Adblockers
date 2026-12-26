import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from audit_upstream_sources import compare_ublock_inventory


class UBlockInventoryAuditTests(unittest.TestCase):
    def test_exact_recursive_txt_inventory_matches(self):
        expected = {"core.txt", "annoyances/cookies.txt"}
        tree = [
            {"type": "blob", "path": "filters/core.txt"},
            {"type": "blob", "path": "filters/annoyances/cookies.txt"},
            {"type": "blob", "path": "filters/readme.md"},
            {"type": "tree", "path": "filters/archive.txt"},
            {"type": "blob", "path": "assets/other.txt"},
        ]
        result = compare_ublock_inventory(expected, tree)
        self.assertEqual(result["status"], "MATCH")
        self.assertEqual(result["live_file_count"], 2)
        self.assertEqual(result["added_paths"], [])
        self.assertEqual(result["removed_paths"], [])

    def test_new_recursive_txt_file_is_detected(self):
        expected = {"core.txt"}
        tree = [
            {"type": "blob", "path": "filters/core.txt"},
            {"type": "blob", "path": "filters/new-filter.txt"},
        ]
        result = compare_ublock_inventory(expected, tree)
        self.assertEqual(result["status"], "CHANGED")
        self.assertEqual(result["added_paths"], ["new-filter.txt"])
        self.assertEqual(result["removed_paths"], [])

    def test_removed_recursive_txt_file_is_detected(self):
        expected = {"core.txt", "old/filter.txt"}
        tree = [{"type": "blob", "path": "filters/core.txt"}]
        result = compare_ublock_inventory(expected, tree)
        self.assertEqual(result["status"], "CHANGED")
        self.assertEqual(result["added_paths"], [])
        self.assertEqual(result["removed_paths"], ["old/filter.txt"])


if __name__ == "__main__":
    unittest.main()
