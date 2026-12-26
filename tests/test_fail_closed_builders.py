import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_adguard
import build_easylist
import build_hagezi
import build_mobile_adblock
import build_shadowwhisperer
import build_ublockorigin


class FailClosedSrsBuildTests(unittest.TestCase):
    def _redirect_outputs(self, module, temp: pathlib.Path, stem: str):
        stage = temp / "stage"
        final = temp / "final"
        stage.mkdir()
        final.mkdir()
        publish = mock.Mock()
        return [
            mock.patch.object(module, "SRS_OUT", stage / f"{stem}.srs"),
            mock.patch.object(module, "FINAL_SRS_OUT", final / f"{stem}.srs"),
            mock.patch.object(module, "publish_outputs", new=publish),
            mock.patch.object(module, "TXT_OUT", stage / f"{stem}.txt"),
            mock.patch.object(module, "FINAL_TXT_OUT", final / f"{stem}.txt"),
        ], publish

    def test_adguard_zero_supported_rules_does_not_publish_txt_or_stale_srs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            patches, publish = self._redirect_outputs(build_adguard, root, "adguard")
            with patches[0], patches[1], patches[2], patches[3], patches[4]:
                with mock.patch.object(build_adguard, "SOURCES", [("fixture", "https://example.test/list")]), \
                     mock.patch.object(build_adguard, "fetch_source", return_value="||ads.example.com^"), \
                     mock.patch.object(build_adguard, "convert_adguard", return_value=0), \
                     self.assertRaises(RuntimeError):
                    build_adguard.main()
            publish.assert_not_called()

    def test_hagezi_zero_supported_rules_does_not_publish_txt_or_stale_srs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            patches, publish = self._redirect_outputs(build_hagezi, root, "hagezi")
            with patches[0], patches[1], patches[2], patches[3], patches[4]:
                with mock.patch.object(build_hagezi, "read_sources", return_value=[("fixture", "https://example.test/list")]), \
                     mock.patch.object(build_hagezi, "fetch", return_value="||ads.example.com^\\n"), \
                     mock.patch.object(build_hagezi, "convert_adguard", return_value=0), \
                     self.assertRaises(RuntimeError):
                    build_hagezi.main()
            publish.assert_not_called()

    def test_easylist_zero_dns_domains_does_not_publish_txt_or_stale_srs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            patches, publish = self._redirect_outputs(build_easylist, root, "easylist")
            with patches[0], patches[1], patches[2], patches[3], patches[4]:
                with mock.patch.object(build_easylist, "fetch", return_value="example.com##.sponsor\\n"), \
                     self.assertRaises(RuntimeError):
                    build_easylist.main()
            publish.assert_not_called()

    def test_mobile_zero_dns_domains_does_not_publish_txt_or_stale_srs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            patches, publish = self._redirect_outputs(build_mobile_adblock, root, "mobile")
            with patches[0], patches[1], patches[2], patches[3], patches[4]:
                with mock.patch.object(build_mobile_adblock, "SOURCES", [("fixture", "https://example.test/list")]), \
                     mock.patch.object(build_mobile_adblock, "fetch", return_value="example.com##.sponsor\\n"), \
                     self.assertRaises(RuntimeError):
                    build_mobile_adblock.main()
            publish.assert_not_called()

    def test_shadow_all_push_domains_does_not_publish_empty_srs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            patches, publish = self._redirect_outputs(build_shadowwhisperer, root, "shadow")
            with patches[0], patches[1], patches[2], patches[3], patches[4]:
                with mock.patch.object(build_shadowwhisperer, "CATEGORIES", ["Ads"]), \
                     mock.patch.object(build_shadowwhisperer, "fetch_category", return_value="fcm.googleapis.com\\n"), \
                     self.assertRaisesRegex(RuntimeError, "after push-service exclusions"):
                    build_shadowwhisperer.main()
            publish.assert_not_called()

    def test_ublock_empty_dns_conversion_is_rejected(self):
        with self.assertRaises(RuntimeError):
            build_ublockorigin.require_dns_domains([])


if __name__ == "__main__":
    unittest.main()
