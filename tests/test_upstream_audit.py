import hashlib
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from audit_upstream_sources import audit_one, compare_ublock_inventory, fetch_ublock_tree


class UBlockInventoryAuditTests(unittest.TestCase):
    def test_repository_artifact_snapshot_is_compared_locally(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            artifact = root / "rules" / "mobile-adblock.txt"
            artifact.parent.mkdir()
            data = b"source snapshot\\n"
            artifact.write_bytes(data)
            item = {
                "manifest": "mobile-adblock.json",
                "source_id": "mobile-adblock",
                "kind": "repository_artifact",
                "path": "rules/mobile-adblock.txt",
                "expected_sha256": hashlib.sha256(data).hexdigest(),
            }
            with mock.patch("audit_upstream_sources.ROOT", root):
                result = audit_one(item)
            self.assertEqual(result["status"], "MATCH")
            self.assertEqual(result["actual_bytes"], len(data))

    def test_repository_artifact_hash_mismatch_is_detected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            artifact = root / "rules" / "mobile-adblock.txt"
            artifact.parent.mkdir()
            artifact.write_bytes(b"newer source\\n")
            item = {
                "manifest": "mobile-adblock.json",
                "source_id": "mobile-adblock",
                "kind": "repository_artifact",
                "path": "rules/mobile-adblock.txt",
                "expected_sha256": hashlib.sha256(b"old source\\n").hexdigest(),
            }
            with mock.patch("audit_upstream_sources.ROOT", root):
                result = audit_one(item)
            self.assertEqual(result["status"], "CHANGED")

    def test_inventory_request_uses_available_github_token(self):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        response.status = 200
        response.read.return_value = json.dumps({
            "truncated": False,
            "tree": [{"type": "blob", "path": "filters/core.txt"}],
        }).encode("utf-8")
        with mock.patch.dict("os.environ", {"GITHUB_TOKEN": "test-token"}), \
             mock.patch("audit_upstream_sources.urllib.request.urlopen", return_value=response) as urlopen:
            tree = fetch_ublock_tree("uBlockOrigin/uAssets", "master")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        self.assertEqual(tree[0]["path"], "filters/core.txt")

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
