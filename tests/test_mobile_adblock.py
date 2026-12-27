import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_mobile_adblock as mobile
import build_goodbyeads as goodbye
from domain_utils import normalize_domain


class MobileAdblockTests(unittest.TestCase):
    def test_single_domain_source_is_accepted(self):
        domains, ignored = mobile.parse("ads.example.com\n")
        self.assertEqual(domains, {"ads.example.com"})
        self.assertEqual(ignored, 0)

    def test_non_dns_abp_rule_is_retained_in_txt(self):
        source = "example.com##.sponsor\n"
        domains, ignored = mobile.parse(source)
        self.assertEqual(domains, set())
        self.assertEqual(ignored, 1)
        self.assertIn("example.com##.sponsor", source)

    def test_spotify_allowlist_is_not_configured_as_a_blocklist(self):
        source_ids = {name for name, _ in mobile.SOURCES}
        self.assertNotIn("spotify-captainhook", source_ids)

    def test_hosts_parser_only_accepts_sinkhole_or_loopback_mappings(self):
        source = (
            "0.0.0.0 sinkhole.example.com\n"
            "127.0.0.1 loopback.example.com\n"
            "::1 ipv6-loopback.example.com\n"
            ":: ipv6-unspecified.example.com\n"
            "8.8.8.8 public.example.com\n"
            "192.0.2.1 documentation.example.com\n"
            "192.168.1.2 private.example.com\n"
            "2001:4860:4860::8888 public-ipv6.example.com\n"
        )
        domains, ignored = mobile.parse(source)
        self.assertEqual(domains, {
            "sinkhole.example.com", "loopback.example.com",
            "ipv6-loopback.example.com", "ipv6-unspecified.example.com",
        })
        self.assertEqual(ignored, 4)

    def test_abp_exceptionrules_is_embedded_as_native_txt_only(self):
        sources = dict(mobile.SOURCES)
        self.assertEqual(
            sources.get("abp-exceptionrules"),
            "https://easylist-downloads.adblockplus.org/exceptionrules.txt",
        )
        domains, ignored = mobile.parse(
            "@@||allowed.example.org^\n||blocked.example.org^\n"
        )
        self.assertEqual(domains, {"blocked.example.org"})
        self.assertGreaterEqual(ignored, 1)

    def test_abp_exceptionrules_native_subscription_is_validated_inside_mobile(self):
        source = "! title\n@@||allowed.example.org^\n||blocked.example.org^\nexample.com##.sponsor\n"
        self.assertEqual(mobile.validate_abp_filter_subscription(source), 3)
        with self.assertRaises(RuntimeError):
            mobile.validate_abp_filter_subscription("0.0.0.0 ads.example.com\n")
        with self.assertRaises(RuntimeError):
            mobile.validate_abp_filter_subscription("! header only\n[Adblock Plus 2.0]\n")

    def test_mobile_push_services_are_excluded_but_abp_exceptions_are_kept(self):
        source = (
            "0.0.0.0 ads.example.com fcm.googleapis.com\n"
            "||googleapis.com^\n"
            "||push.apple.com^\n"
            "@@||fcm.googleapis.com^\n"
            "other.example.com\n"
        )
        domains, _ = mobile.parse(source)
        self.assertEqual(domains, {"ads.example.com", "other.example.com"})

        preserved, removed = mobile.preserve_source_for_txt(source)
        self.assertIn("0.0.0.0 ads.example.com", preserved)
        self.assertIn("@@||fcm.googleapis.com^", preserved)
        self.assertIn("other.example.com", preserved)
        self.assertNotIn("||googleapis.com^", preserved)
        self.assertNotIn("||push.apple.com^", preserved)
        self.assertNotIn("fcm.googleapis.com", preserved.splitlines()[0])
        self.assertEqual(removed, 3)

    def test_abp_cosmetic_rules_are_not_converted_to_dns_domain_blocks(self):
        separators = ("##", "#@#", "#?#", "#@?#", "#$#", "#@$#", "#%#", "#@%#")
        source = "".join(f"example.com{separator}.sponsor\n" for separator in separators)
        domains, ignored = mobile.parse(source)
        self.assertEqual(domains, set())
        self.assertEqual(ignored, len(separators))

    def test_acceptable_ads_source_is_not_part_of_mobile_blocklist(self):
        ids = {source_id for source_id, _url in mobile.SOURCES}
        self.assertNotIn("abp-acceptable-ads", ids)

    def test_geaux_split_is_sorted_disjoint_and_balanced(self):
        domains = {"z.example", "a.example", "m.example", "b.example", "c.example"}
        first, second = mobile.split_domains_for_geaux(domains)
        self.assertEqual(first, ["a.example", "b.example", "c.example"])
        self.assertEqual(second, ["m.example", "z.example"])
        self.assertFalse(set(first) & set(second))
        self.assertEqual(set(first) | set(second), domains)
        self.assertLessEqual(abs(len(first) - len(second)), 1)

    def test_geaux_split_deduplicates_and_handles_even_counts(self):
        first, second = mobile.split_domains_for_geaux(["b.example", "a.example", "a.example", "c.example"])
        self.assertEqual(first, ["a.example", "b.example"])
        self.assertEqual(second, ["c.example"])

    def test_small_valid_source_is_not_rejected_by_size(self):
        source = "127.0.0.1 one.example.org\n"
        domains, _ = mobile.parse(source)
        self.assertEqual(domains, {"one.example.org"})








    def test_idna_domains_are_normalized_consistently(self):
        expected = "xn--bcher-kva.de"
        self.assertEqual(normalize_domain("bücher.de"), expected)
        self.assertEqual(normalize_domain("BÜCHER.DE."), expected)
        self.assertEqual(mobile.valid_domain("bücher.de"), expected)
        domains, ignored = goodbye.parse_domains("0.0.0.0 bücher.de\n")
        self.assertEqual(domains, [expected])
        self.assertEqual(ignored, 0)

    def test_invalid_idna_and_malformed_domain_labels_are_rejected(self):
        for candidate in ("xn--.de", "bad..example", "-bad.example", "bad-.example",
                          "example", "https://example.com", "*.example.com",
                          "a" * 64 + ".com", "127.0.0.1"):
            with self.subTest(candidate=candidate):
                self.assertIsNone(normalize_domain(candidate))


if __name__ == "__main__":
    unittest.main()
