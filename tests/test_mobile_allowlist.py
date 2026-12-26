import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_mobile_allowlist as allowlist


class MobileAllowlistTests(unittest.TestCase):
    def test_only_exception_rules_are_accepted(self):
        self.assertEqual(allowlist.validate_allowlist("! title\n@@||allowed.example^\n"), 1)

    def test_cosmetic_exception_rules_are_accepted(self):
        source = (
            "! exception rules\n"
            "abbreviations.com,definitions.net,convert.net#@#.adunit\n"
            "#@#.generic-ad-placeholder\n"
        )
        self.assertEqual(allowlist.validate_allowlist(source), 2)

    def test_malformed_cosmetic_exceptions_are_rejected(self):
        with self.assertRaises(RuntimeError):
            allowlist.validate_allowlist("example.com#@#\n")
        with self.assertRaises(RuntimeError):
            allowlist.validate_allowlist("bad domain#@#.adunit\n")

    def test_regular_cosmetic_blocking_rules_are_rejected(self):
        with self.assertRaises(RuntimeError):
            allowlist.validate_allowlist("example.com##.adunit\n")

    def test_blocking_rules_are_rejected(self):
        with self.assertRaises(RuntimeError):
            allowlist.validate_allowlist("@@||allowed.example^\n||blocked.example^\n")

    def test_empty_allowlist_is_rejected(self):
        with self.assertRaises(RuntimeError):
            allowlist.validate_allowlist("! header\n\n")

    def test_rendered_file_is_explicitly_allowlist_only(self):
        rendered = allowlist.render_txt("@@||allowed.example^\n", "https://example.org/list")
        self.assertTrue(rendered.startswith("! Hiddify-Adblockers: Mobile Allowlist"))
        self.assertIn("@@||allowed.example^\n", rendered)


if __name__ == "__main__":
    unittest.main()
