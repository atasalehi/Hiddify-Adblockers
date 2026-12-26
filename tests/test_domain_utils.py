import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from domain_utils import normalize_domain


class DomainValidationTests(unittest.TestCase):
    def test_ascii_and_idna_domains_normalize_to_ascii(self):
        self.assertEqual(normalize_domain("Example.COM"), "example.com")
        self.assertEqual(normalize_domain("example.com."), "example.com")
        self.assertEqual(normalize_domain("bücher.de"), "xn--bcher-kva.de")

    def test_invalid_domain_syntax_is_rejected(self):
        candidates = (
            "", "example", "bad..example", "-bad.example", "bad-.example",
            "*.example.com", "https://example.com", "127.0.0.1",
            "a" * 64 + ".com", "a" * 250 + ".com", "xn--.de",
            "xn--invalid-punycode-.de",
        )
        for candidate in candidates:
            with self.subTest(candidate=candidate):
                self.assertIsNone(normalize_domain(candidate))


if __name__ == "__main__":
    unittest.main()
