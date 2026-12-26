import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from adguard_convert import convert_adguard


class AdguardConvertTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.source = self.root / "source.txt"
        self.source.write_text("||ads.example.com^\n", encoding="utf-8")
        self.output = self.root / "output.srs"

    def tearDown(self):
        self.temp.cleanup()

    def _converter_result(self, stdout="", stderr="", create_output=True):
        def run(args, **kwargs):
            if create_output:
                target = pathlib.Path(args[args.index("--output") + 1])
                target.write_bytes(b"binary-srs")
            return mock.Mock(stdout=stdout, stderr=stderr)
        return run

    def test_returns_parsed_rule_count(self):
        with mock.patch("adguard_convert.subprocess.run", side_effect=self._converter_result(stderr="INFO parsed rules: 2/3\n")):
            self.assertEqual(convert_adguard(self.source, self.output), 2)
        self.assertTrue(self.output.is_file())

    def test_zero_supported_rules_removes_staged_srs(self):
        with mock.patch("adguard_convert.subprocess.run", side_effect=self._converter_result(stderr="INFO parsed rules: 0/3\n")):
            self.assertEqual(convert_adguard(self.source, self.output), 0)
        self.assertFalse(self.output.exists())

    def test_nonempty_output_without_count_fails_closed(self):
        with mock.patch("adguard_convert.subprocess.run", side_effect=self._converter_result(stderr="conversion complete\n")):
            with self.assertRaisesRegex(RuntimeError, "did not report its parsed-rule count"):
                convert_adguard(self.source, self.output)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
