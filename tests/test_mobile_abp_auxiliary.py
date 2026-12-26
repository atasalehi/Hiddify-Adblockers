import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_mobile_abp_auxiliary as auxiliary


class MobileABPAuxiliaryTests(unittest.TestCase):
    def test_network_and_exception_rules_are_accepted(self):
        self.assertEqual(auxiliary.validate_filter_subscription("! title\n@@||allowed.example^\n||blocked.example^\n"), 2)

    def test_wildcard_network_filters_are_accepted(self):
        self.assertEqual(
            auxiliary.validate_filter_subscription("*$document\\n*://example.com/ads/*\\n"),
            2,
        )

    def test_cosmetic_filters_and_exceptions_are_accepted(self):
        source = "reddit.com##.promotedvideolink\nabbreviations.com,definitions.net#@#.adunit\n#@#.generic-ad-placeholder\n"
        self.assertEqual(auxiliary.validate_filter_subscription(source), 3)

    def test_mixed_upstream_filter_syntax_is_preserved(self):
        source = "||similarsites.com*px.gif?ch=2&rn=$domain=similarsites.com\nreddit.com##.promotedvideolink\n@@||allowed.example^\nexample.com#@#.adunit\n"
        rendered = auxiliary.render_txt(source, "https://example.org/exceptionrules.txt")
        self.assertIn(source, rendered)
        self.assertIn("network, exception and cosmetic filters", rendered)

    def test_hosts_file_or_plain_text_is_not_misidentified_as_abp(self):
        with self.assertRaises(RuntimeError):
            auxiliary.validate_filter_subscription("0.0.0.0 ads.example.com\n")
        with self.assertRaises(RuntimeError):
            auxiliary.validate_filter_subscription("this is not a filter list\n")

    def test_empty_source_is_rejected(self):
        with self.assertRaises(RuntimeError):
            auxiliary.validate_filter_subscription("! header\n[Adblock Plus 2.0]\n")

    def test_no_srs_is_described_in_output(self):
        rendered = auxiliary.render_txt("||ads.example^\n", "https://example.org/list")
        self.assertTrue(rendered.startswith("! Hiddify-Adblockers: Mobile ABP auxiliary subscription"))
        self.assertIn("no SRS", rendered)


if __name__ == "__main__":
    unittest.main()
