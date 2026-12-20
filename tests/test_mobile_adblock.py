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


class MobileAdblockTests(unittest.TestCase):
    def test_single_domain_source_is_accepted(self):
        domains, ignored = mobile.parse("ads.example.com\n")
        self.assertEqual(domains, {"ads.example.com"})
        self.assertEqual(ignored, 0)

    def test_non_dns_abp_rule_is_retained_in_txt(self):
        source = "example.com##.sponsor\n"
        domains, ignored = mobile.parse(source)
        preserved, removed = mobile.preserve_source_without_push_endpoints("cosmetic", source)
        self.assertEqual(domains, set())
        self.assertEqual(ignored, 1)
        self.assertIn("example.com##.sponsor", preserved)
        self.assertEqual(removed, 0)

    def test_hosts_entry_keeps_non_push_hosts(self):
        source = "0.0.0.0 ads.example.com fcm.googleapis.com\n"
        preserved, removed = mobile.preserve_source_without_push_endpoints("hosts", source)
        self.assertIn("0.0.0.0 ads.example.com", preserved)
        self.assertNotIn("fcm.googleapis.com", preserved)
        self.assertEqual(removed, 1)

    def test_push_parent_domains_and_fcm_aliases_are_excluded(self):
        source = (
            "||ads.example.com^\n"
            "||fcm.googleapis.com^\n"
            "||fcmtoken.googleapis.com^\n"
            "||fcm-xmpp.googleapis.com^\n"
            "||dcintl.push.heytapmobi.com^\n"
            "||vlcnn.onesignal.com^\n"
            "||googleapis.com^\n"
        )
        preserved, removed = mobile.preserve_source_without_push_endpoints("abp", source)
        self.assertIn("||ads.example.com^", preserved)
        self.assertNotIn("||fcm.googleapis.com^", preserved)
        self.assertNotIn("||fcmtoken.googleapis.com^", preserved)
        self.assertNotIn("||fcm-xmpp.googleapis.com^", preserved)
        self.assertNotIn("||googleapis.com^", preserved)
        self.assertEqual(removed, 6)
        domains, _ = mobile.parse(source)
        eligible = {domain for domain in domains if not mobile.is_push_service_domain(domain)}
        self.assertEqual(eligible, {"ads.example.com"})

    def test_exact_push_abp_rule_is_excluded(self):
        source = "||push.apple.com^\n||ads.example.com^\n"
        preserved, removed = mobile.preserve_source_without_push_endpoints("abp", source)
        self.assertNotIn("push.apple.com", preserved)
        self.assertIn("||ads.example.com^", preserved)
        self.assertEqual(removed, 1)

    def test_spotify_allowlist_is_not_configured_as_a_blocklist(self):
        source_ids = {name for name, _ in mobile.SOURCES}
        self.assertNotIn("spotify-captainhook", source_ids)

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
        self.assertEqual(removed, 10)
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

    def test_goodbyeads_srs_parser_excludes_mobile_push_hosts_and_parents(self):
        source = (
            "0.0.0.0 ads.example.com onesignal.com cdn.onesignal.com "
            "register.xmpush.xiaomi.com api.xmpush.xiaomi.com xmpush.xiaomi.com "
            "fcm.googleapis.com courier-push-apple.com.akadns.net push.apple.com\n"
        )
        domains, ignored = goodbye.parse_domains(source)
        self.assertEqual(domains, ["ads.example.com"])
        self.assertEqual(ignored, 8)

    def test_hagezi_excludes_mobile_push_hosts_subdomains_and_parents(self):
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
        output, removed = hagezi.preserve_source_without_push_endpoints(source)
        self.assertEqual(removed, 10)
        self.assertIn("||ads.example.com^", output)
        self.assertIn("@@||push.apple.com^", output)
        self.assertFalse(any(line.startswith("||push.apple.com^") for line in output.splitlines()))
        for endpoint in (
            "api.xmpush.xiaomi.com", "vip-api.xmpush.xiaomi.com",
            "xmpush.xiaomi.com", "register.xmpush.xiaomi.com",
            "dcintl.push.heytapmobi.com", "vlcnn.onesignal.com",
            "onesignal.com", "googleapis.com",
            "courier-push-apple.com.akadns.net",
        ):
            self.assertNotIn(f"||{endpoint}^", output.splitlines())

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
        self.assertEqual(removed, 10)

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

if __name__ == "__main__":
    unittest.main()
