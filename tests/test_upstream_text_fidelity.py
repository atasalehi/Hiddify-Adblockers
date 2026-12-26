import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_adguard
import build_easylist
import build_hagezi
import build_mobile_abp_auxiliary
import build_mobile_adblock
import build_shadowwhisperer
import build_ublockorigin


class UpstreamTextFidelityTests(unittest.TestCase):
    def test_adguard_keeps_complete_source_section(self):
        source = "! upstream header\r\n||ads.example.com^  \r\n\r\n"
        rendered, _ = build_adguard.render_txt([("fixture", source)])
        self.assertIn(source, rendered)

    def test_easylist_preserves_all_non_push_source_characters(self):
        source = "! header\r\n||ads.example.com^  \r\n\r\n"
        rendered, removed = build_easylist.preserve_source_for_txt(source)
        self.assertEqual(removed, 0)
        self.assertTrue(rendered.endswith(source))

    def test_hagezi_does_not_strip_leading_trailing_whitespace_or_blank_lines(self):
        source = "\r\n  ||ads.example.com^  \r\n\r\n"
        self.assertEqual(build_hagezi.normalize_source_text(source), source)

    def test_mobile_non_push_sources_are_returned_verbatim(self):
        source = "\r\n  ads.example.com  \r\n\r\n"
        preserved, removed = build_mobile_adblock.preserve_source_for_txt(source, "adaway")
        self.assertEqual(preserved, source)
        self.assertEqual(removed, 0)

    def test_mobile_push_filter_only_removes_protected_entries(self):
        source = "ads.example.com  \r\npushwoosh.com\r\n\r\n"
        preserved, removed = build_mobile_adblock.preserve_source_for_txt(
            source, "justvanbloom-appads"
        )
        self.assertEqual(removed, 1)
        self.assertEqual(preserved, "ads.example.com  \r\n\r\n")

    def test_mobile_push_filter_removes_single_label_parent_suffix_only_in_designated_sources(self):
        source = "com\\nads.example.com\\n"
        preserved, removed = build_mobile_adblock.preserve_source_for_txt(
            source, "justvanbloom-appads"
        )
        self.assertEqual(removed, 1)
        self.assertEqual(preserved, "ads.example.com\\n")
        unchanged, unchanged_removed = build_mobile_adblock.preserve_source_for_txt(
            source, "adaway"
        )
        self.assertEqual(unchanged, source)
        self.assertEqual(unchanged_removed, 0)

    def test_mobile_abp_auxiliary_keeps_original_source_text(self):
        source = "\r\n||ads.example.com^  \r\n\r\n"
        rendered = build_mobile_abp_auxiliary.render_txt(
            source, "https://example.test/exceptionrules.txt"
        )
        self.assertTrue(rendered.endswith(source))

    def test_shadow_preserves_non_push_lines_verbatim(self):
        source = "\r\nads.example.com  \r\n\r\n"
        rendered, removed = build_shadowwhisperer.preserve_category_for_txt("Ads", source)
        self.assertEqual(removed, 0)
        self.assertTrue(rendered.endswith(source))

    def test_ublock_preserves_original_file_content(self):
        source = "\r\n||ads.example.com^  \r\n\r\n"
        with tempfile.TemporaryDirectory() as temp:
            output = pathlib.Path(temp) / "ublock.txt"
            build_ublockorigin.write_txt([("fixture.txt", source)], output)
            self.assertTrue(output.read_bytes().decode("utf-8").endswith(source))


if __name__ == "__main__":
    unittest.main()
