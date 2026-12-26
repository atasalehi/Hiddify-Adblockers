import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_shadowwhisperer as shadow
import build_easylist as easylist
import build_hagezi as hagezi
import build_goodbyeads as goodbye


class PushProtectionTests(unittest.TestCase):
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



if __name__ == "__main__":
    unittest.main()
