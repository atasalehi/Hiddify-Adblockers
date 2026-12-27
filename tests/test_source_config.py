import json
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from source_config import read_list, read_scalar, read_sources


class SourceConfigTests(unittest.TestCase):
    def test_reads_mobile_sources_after_exceptionrules_were_embedded(self):
        sources = read_sources(ROOT / "config/sources/mobile-adblock.yaml")
        self.assertEqual(len(sources), 27)
        source_map = dict(sources)
        self.assertEqual(
            source_map.get("abp-exceptionrules"),
            "https://easylist-downloads.adblockplus.org/exceptionrules.txt",
        )
        self.assertNotIn("abp-acceptable-ads", source_map)
        self.assertEqual(
            source_map.get("ultimate-security-filter"),
            "https://filters.adavoid.org/ultimate-security-filter.txt",
        )
        self.assertEqual(
            len({source_map[name] for name in ("ultimate-ad-filter", "ultimate-privacy-filter", "ultimate-security-filter")}),
            3,
        )

    def test_mobile_index_source_counts_match_yaml_config(self):
        sources = read_sources(ROOT / "config/sources/mobile-adblock.yaml")
        index = json.loads((ROOT / "rules/index.json").read_text(encoding="utf-8"))
        mobile_outputs = [
            item for item in index["artifacts"]
            if item.get("source_config") == "config/sources/mobile-adblock.yaml"
        ]
        self.assertEqual(
            {item["path"] for item in mobile_outputs},
            {"rules/mobile-adblock.txt", "rules/mobile-adblock.srs", "rules/mobile-geaux-1.txt", "rules/mobile-geaux-2.txt"},
        )
        self.assertTrue(all(item.get("source_count") == len(sources) for item in mobile_outputs))

    def test_abp_sources_exist_only_in_mobile_collection(self):
        config_dir = ROOT / "config/sources"
        self.assertFalse((config_dir / "easylist.yaml").exists())
        sources = dict(read_sources(config_dir / "mobile-adblock.yaml"))
        self.assertIn("easylist", sources)
        self.assertIn("abp-exceptionrules", sources)
        self.assertIn("abp-anti-circumvention", sources)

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
