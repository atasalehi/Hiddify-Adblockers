import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from source_config import read_list, read_scalar, read_sources


class SourceConfigTests(unittest.TestCase):
    def test_reads_mobile_sources_after_allowlist_split(self):
        sources = read_sources(ROOT / "config/sources/mobile-adblock.yaml")
        self.assertEqual(len(sources), 26)
        self.assertNotIn("abp-acceptable-ads", {source_id for source_id, _ in sources})

    def test_reads_nested_scalars_and_lists(self):
        path = ROOT / "config/sources/shadowwhisperer.yaml"
        self.assertEqual(read_scalar(path, "repository", "upstream"), "https://github.com/ShadowWhisperer/BlockLists")
        self.assertEqual(read_list(path, "categories", "upstream"), ["Ads", "Tracking"])

    def test_duplicate_list_values_are_rejected_after_whitespace_normalization(self):
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "list.yaml"
            path.write_text(
                "upstream:\n  categories:\n    - Ads\n    - ' Ads '\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                read_list(path, "categories", "upstream")

    def test_duplicate_ids_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "sources.yaml"
            path.write_text(
                "sources:\n  - id: same\n    url: https://example.org/a\n"
                "  - id: same\n    url: https://example.org/b\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                read_sources(path)

    def test_non_http_urls_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "sources.yaml"
            path.write_text("sources:\n  - id: bad\n    url: file:///tmp/list\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_sources(path)


if __name__ == "__main__":
    unittest.main()
