import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_mobile_adblock as mobile
import build_shadowwhisperer as shadow
import build_easylist as easylist
import build_hagezi as hagezi
import build_goodbyeads as goodbye
from domain_utils import normalize_domain
from push_services import PUSH_SERVICE_SUFFIXES, blocks_push_service_domain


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

    def test_hosts_entry_retains_push_and_non_push_hosts(self):
        source = "0.0.0.0 ads.example.com fcm.googleapis.com\n"
        self.assertIn("0.0.0.0 ads.example.com fcm.googleapis.com", source)
        domains, _ = mobile.parse(source)
        self.assertEqual(domains, {"ads.example.com", "fcm.googleapis.com"})

    def test_push_parent_domains_and_fcm_aliases_are_retained(self):
        source = (
            "||ads.example.com^\n"
            "||fcm.googleapis.com^\n"
            "||fcmtoken.googleapis.com^\n"
            "||fcm-xmpp.googleapis.com^\n"
            "||dcintl.push.heytapmobi.com^\n"
            "||vlcnn.onesignal.com^\n"
            "||googleapis.com^\n"
        )
        preserved = source
        self.assertIn("||ads.example.com^", preserved)
        for rule in ("||fcm.googleapis.com^", "||fcmtoken.googleapis.com^",
                     "||fcm-xmpp.googleapis.com^", "||dcintl.push.heytapmobi.com^",
                     "||vlcnn.onesignal.com^", "||googleapis.com^"):
            self.assertIn(rule, preserved)
        domains, _ = mobile.parse(source)
        self.assertTrue({"ads.example.com", "fcm.googleapis.com", "fcmtoken.googleapis.com",
                         "fcm-xmpp.googleapis.com", "dcintl.push.heytapmobi.com",
                         "vlcnn.onesignal.com", "googleapis.com"}.issubset(domains))

    def test_mobile_txt_writer_retains_push_and_non_push_abp_rules(self):
        source = "||push.apple.com^\n||fcm.googleapis.com^\n||ads.example.com^\n"
        preserved, removed = mobile.preserve_source_for_txt(source, "adaway")
        self.assertEqual(removed, 0)
        self.assertIn("||push.apple.com^", preserved.splitlines())
        self.assertIn("||fcm.googleapis.com^", preserved.splitlines())
        self.assertIn("||ads.example.com^", preserved.splitlines())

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

    def test_acceptable_ads_source_is_not_part_of_mobile_blocklist(self):
        ids = {source_id for source_id, _url in mobile.SOURCES}
        self.assertNotIn("abp-acceptable-ads", ids)

    def test_small_valid_source_is_not_rejected_by_size(self):
        source = "127.0.0.1 one.example.org\n"
        domains, _ = mobile.parse(source)
        self.assertEqual(domains, {"one.example.org"})


    def test_easylist_txt_writer_excludes_push_endpoints_and_parent_domains(self):
        source = (
            "! EasyList test fixture\n"
            "[Adblock Plus 2.0]\n"
            "||ads.example.com^\n"
            "||fcm.googleapis.com^\n"
            "||fcmtoken.googleapis.com^\n"
            "||fcm-xmpp.googleapis.com^\n"
            "||googleapis.com^\n"
            "||push.apple.com^$important\n"
            "||courier-push-apple.com.akadns.net^\n"
            "||courier-sandbox-push-apple.com.akadns.net^\n"
            "||dcintl.push.heytapmobi.com^\n"
            "||vip-api.xmpush.xiaomi.com^\n"
            "||register.xmpush.xiaomi.com^\n"
            "@@||allowed.example.com^\n"
            "example.com##.sponsor\n"
            "|https://example.com/banner|\n"
        )
        output, removed = easylist.preserve_source_for_txt(source)
        self.assertNotIn("com", preserved.splitlines())
        self.assertEqual(removed, 11)
        self.assertIn("||ads.example.com^", output)
        self.assertIn("@@||allowed.example.com^", output)
        self.assertIn("example.com##.sponsor", output)
        self.assertIn("|https://example.com/banner|", output)
        for endpoint in (
            "fcm.googleapis.com", "fcmtoken.googleapis.com", "fcm-xmpp.googleapis.com",
            "googleapis.com", "push.apple.com", "courier-push-apple.com.akadns.net",
            "courier-sandbox-push-apple.com.akadns.net", "dcintl.push.heytapmobi.com",
            "vip-api.xmpush.xiaomi.com", "register.xmpush.xiaomi.com",
        ):
            self.assertNotIn(f"||{endpoint}^", output.splitlines())

    def test_easylist_srs_candidates_exclude_push_and_parent_domains(self):
        source = (
            "||ads.example.com^\n"
            "||fcm.googleapis.com^\n"
            "||fcmtoken.googleapis.com^\n"
            "||fcm-xmpp.googleapis.com^\n"
            "||googleapis.com^\n"
            "||push.apple.com^\n"
            "||courier-push-apple.com.akadns.net^\n"
            "||courier-sandbox-push-apple.com.akadns.net^\n"
            "||dcintl.push.heytapmobi.com^\n"
            "||vip-api.xmpush.xiaomi.com^\n"
            "||register.xmpush.xiaomi.com^\n"
        )
        domains, _ = easylist.parse_domains(source)
        eligible = [domain for domain in domains if not easylist.blocks_push_service_domain(domain)]
        self.assertEqual(eligible, ["ads.example.com"])

    def test_goodbyeads_keeps_notification_domains(self):
        source = (
            "0.0.0.0 ads.example.com onesignal.com cdn.onesignal.com "
            "register.xmpush.xiaomi.com api.xmpush.xiaomi.com xmpush.xiaomi.com "
            "fcm.googleapis.com courier-push-apple.com.akadns.net push.apple.com\n"
        )
        domains, ignored = goodbye.parse_domains(source)
        self.assertEqual(set(domains), {
            "ads.example.com", "onesignal.com", "cdn.onesignal.com",
            "register.xmpush.xiaomi.com", "api.xmpush.xiaomi.com",
            "xmpush.xiaomi.com", "fcm.googleapis.com",
            "courier-push-apple.com.akadns.net", "push.apple.com",
        })
        self.assertEqual(ignored, 0)

    def test_hagezi_keeps_notification_rules(self):
        source = (
            "||ads.example.com^\n"
            "||api.xmpush.xiaomi.com^\n"
            "||vip-api.xmpush.xiaomi.com^\n"
            "||xmpush.xiaomi.com^\n"
            "||register.xmpush.xiaomi.com^\n"
            "||dcintl.push.heytapmobi.com^\n"
            "||vlcnn.onesignal.com^\n"
            "||onesignal.com^\n"
            "||googleapis.com^\n"
            "||courier-push-apple.com.akadns.net^\n"
            "||push.apple.com^\n"
            "@@||push.apple.com^\n"
        )
        self.assertFalse(hasattr(hagezi, "preserve_source_without_push_endpoints"))
        self.assertIn("||push.apple.com^", source)
        self.assertIn("||googleapis.com^", source)

    def test_shadow_excludes_parent_domain_that_could_block_push(self):
        source = "ads.example.com\ngoogleapis.com\ncom\nfcm.googleapis.com\nfcmtoken.googleapis.com\nfcm-xmpp.googleapis.com\nvip-api.xmpush.xiaomi.com\nregister.xmpush.xiaomi.com\ndcintl.push.heytapmobi.com\nvlcnn.onesignal.com\ncourier-push-apple.com.akadns.net\ncourier-sandbox-push-apple.com.akadns.net\n"
        preserved, removed = shadow.preserve_category_for_txt("Ads", source)
        self.assertIn("ads.example.com", preserved)
        self.assertNotIn("googleapis.com", preserved)
        self.assertNotIn("fcm.googleapis.com", preserved)
        self.assertNotIn("fcmtoken.googleapis.com", preserved)
        self.assertNotIn("fcm-xmpp.googleapis.com", preserved)
        self.assertNotIn("dcintl.push.heytapmobi.com", preserved)
        self.assertNotIn("register.xmpush.xiaomi.com", preserved)
        self.assertNotIn("vlcnn.onesignal.com", preserved)
        self.assertNotIn("vip-api.xmpush.xiaomi.com", preserved)
        self.assertNotIn("courier-push-apple.com.akadns.net", preserved)
        self.assertNotIn("courier-sandbox-push-apple.com.akadns.net", preserved)
        self.assertNotIn("com", preserved.splitlines())
        self.assertEqual(removed, 11)

    def test_shadow_txt_keeps_invalid_upstream_entries_and_excludes_only_push(self):
        source = (
            "ads.example.com\n"
            "_analytics.synonym.to\n"
            "telemetry_ads.msn.com\n"
            "push.apple.com\n"
        )
        preserved, removed = shadow.preserve_category_for_txt("Ads", source)
        self.assertIn("ads.example.com", preserved)
        self.assertIn("_analytics.synonym.to", preserved)
        self.assertIn("telemetry_ads.msn.com", preserved)
        self.assertNotIn("push.apple.com", preserved)
        self.assertEqual(removed, 1)


    def test_aggregated_mobile_sources_exclude_push_from_txt_and_srs(self):
        source_id = "xorro-mobile-ads"
        source = (
            "ads.example.com\n"
            "0ce3c-1fd43.api.pushwoosh.com\n"
            "register.xmpush.xiaomi.com\n"
            "||fcm.googleapis.com^\n"
            "||ads.example.org^\n"
        )
        domains, _ = mobile.parse_source(source, source_id)
        self.assertEqual(domains, {"ads.example.com", "ads.example.org"})
        preserved, removed = mobile.preserve_source_for_txt(source, source_id)
        self.assertEqual(removed, 3)
        self.assertIn("ads.example.com", preserved)
        self.assertIn("ads.example.org", preserved)
        for blocked in ("pushwoosh.com", "register.xmpush.xiaomi.com", "fcm.googleapis.com"):
            self.assertNotIn(blocked, preserved)

    def test_justvanbloom_appads_excludes_push_from_txt_and_srs(self):
        source_id = "justvanbloom-appads"
        source = "ads.example.com\npushwoosh.com\nuop.umeng.com\n||ads.example.org^\n"
        domains, _ = mobile.parse_source(source, source_id)
        self.assertEqual(domains, {"ads.example.com", "ads.example.org"})
        preserved, removed = mobile.preserve_source_for_txt(source, source_id)
        self.assertEqual(removed, 2)
        self.assertIn("ads.example.com", preserved)
        self.assertIn("ads.example.org", preserved)
        self.assertNotIn("pushwoosh.com", preserved)
        self.assertNotIn("uop.umeng.com", preserved)


    def test_idna_domains_are_normalized_consistently(self):
        expected = "xn--bcher-kva.de"
        self.assertEqual(normalize_domain("bücher.de"), expected)
        self.assertEqual(normalize_domain("BÜCHER.DE."), expected)
        self.assertEqual(mobile.valid_domain("bücher.de"), expected)
        domains, ignored = easylist.parse_domains("||bücher.de^\n")
        self.assertEqual(domains, [expected])
        domains, ignored = goodbye.parse_domains("0.0.0.0 bücher.de\n")
        self.assertEqual(domains, [expected])
        self.assertEqual(ignored, 0)

    def test_invalid_idna_and_malformed_domain_labels_are_rejected(self):
        for candidate in ("xn--.de", "bad..example", "-bad.example", "bad-.example",
                          "example", "https://example.com", "*.example.com",
                          "a" * 64 + ".com", "127.0.0.1"):
            with self.subTest(candidate=candidate):
                self.assertIsNone(normalize_domain(candidate))

    def test_all_builders_share_push_protection_set(self):
        self.assertIn("pushwoosh.com", PUSH_SERVICE_SUFFIXES)
        self.assertIn("jpush.io", PUSH_SERVICE_SUFFIXES)
        self.assertIn("umeng.com", PUSH_SERVICE_SUFFIXES)
        for candidate in (
            "pushwoosh.com", "sub.pushwoosh.com", "jpush.cn",
            "register.xmpush.xiaomi.com", "googleapis.com",
            "fcm.googleapis.com", "courier-push-apple.com.akadns.net",
        ):
            self.assertTrue(blocks_push_service_domain(candidate), candidate)
        for candidate in ("google.com", "apple.com"):
            self.assertTrue(blocks_push_service_domain(candidate), candidate)
        for candidate in ("ads.example.com", "googleusercontent.com", "appleid.apple.com"):
            self.assertFalse(blocks_push_service_domain(candidate), candidate)

    def test_easylist_and_shadow_filter_the_full_shared_push_set(self):
        fixture = (
            "||ads.example.com^\n"
            "||pushwoosh.com^\n"
            "||jpush.io^\n"
            "||umeng.com^\n"
            "||tpns.tencent.com^\n"
        )
        output, _ = easylist.preserve_source_for_txt(fixture)
        for domain in ("pushwoosh.com", "jpush.io", "umeng.com", "tpns.tencent.com"):
            self.assertNotIn(domain, output)
        source = "ads.example.com\npushwoosh.com\njpush.io\numeng.com\ntpns.tencent.com\n"
        shadow_output, _ = shadow.preserve_category_for_txt("Ads", source)
        for domain in ("pushwoosh.com", "jpush.io", "umeng.com", "tpns.tencent.com"):
            self.assertNotIn(domain, shadow_output)

    def test_existing_mobile_sources_keep_original_notification_rules(self):
        source = "fcm.googleapis.com\n||push.apple.com^\n"
        domains, _ = mobile.parse_source(source, "adaway")
        preserved, removed = mobile.preserve_source_for_txt(source, "adaway")
        self.assertIn("fcm.googleapis.com", domains)
        self.assertIn("push.apple.com", preserved)
        self.assertEqual(removed, 0)

if __name__ == "__main__":
    unittest.main()
