import importlib.util
import pathlib
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock
ROOT=pathlib.Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location("capture_upstream",ROOT/"scripts"/"capture_upstream.py")
capture_upstream=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(capture_upstream)
import sys
sys.path.insert(0, str(ROOT / "scripts"))
UBO_SPEC=importlib.util.spec_from_file_location("build_ublockorigin", ROOT/"scripts"/"build_ublockorigin.py")
build_ublockorigin=importlib.util.module_from_spec(UBO_SPEC); UBO_SPEC.loader.exec_module(build_ublockorigin)
class CaptureUpstreamTests(unittest.TestCase):

    def test_ublock_git_snapshot_directory_matches_capture_validator(self):
        workflow = "Sync All Sources"
        run_id = "52161703604"
        expected = capture_upstream.snapshot_directory(
            workflow, "build_ublockorigin.py", run_id
        )
        actual = build_ublockorigin.git_snapshot_directory(workflow, run_id)
        self.assertEqual(actual.relative_to(ROOT), expected)

    def test_mobile_txt_parity_reconstructs_push_exclusions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            snapshot = root / "snapshot"
            snapshot.mkdir()
            (root / "rules").mkdir()
            content = "fcm.googleapis.com\nads.example.com  \n"
            (snapshot / "001.txt").write_text(content, encoding="utf-8", newline="")
            preserved = "ads.example.com  \n"
            expected = (
                "! Hiddify-Adblockers: Mobile Adblock source collection\n"
                "! Native source rules are retained except explicit mobile push-service blocks; SRS contains only DNS-convertible non-push domains.\n"
                "! ===== Mobile Adblock upstream: fixture =====\n"
                "! Source: https://example.test/list\n"
                + preserved
            )
            (root / "rules/mobile-adblock.txt").write_text(expected, encoding="utf-8", newline="")
            module = SimpleNamespace(
                SOURCES=[("fixture", "https://example.test/list")],
                preserve_source_for_txt=lambda value: (preserved, 1),
            )
            with mock.patch.object(capture_upstream, "_load_builder_module", return_value=module):
                result = capture_upstream.audit_txt_parity(
                    "build_mobile_adblock.py", snapshot, [{"file": "001.txt"}], root=root
                )
            self.assertEqual(result["status"], "exact_except_push_service_exclusions")
            self.assertEqual(result["source_count"], 1)
            self.assertEqual(result["excluded_push_lines"], 1)

    def test_mobile_embedded_easylist_uses_official_upstream_without_local_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            snapshot = root / "snapshot"
            (root / "rules").mkdir(parents=True)
            snapshot.mkdir()
            content = "||ads.example.com^\n! stable snapshot\n"
            (snapshot / "001.txt").write_text(content, encoding="utf-8", newline="")
            source_url = "https://easylist.to/easylist/easylist.txt"
            expected = (
                "! Hiddify-Adblockers: Mobile Adblock source collection\n"
                "! Native source rules are retained except explicit mobile push-service blocks; SRS contains only DNS-convertible non-push domains.\n"
                "! ===== Mobile Adblock upstream: easylist =====\n"
                f"! Source: {source_url}\n"
                + content
            )
            (root / "rules/mobile-adblock.txt").write_text(expected, encoding="utf-8", newline="")
            module = SimpleNamespace(
                SOURCES=[("easylist", source_url)],
                preserve_source_for_txt=lambda value: (value, 0),
            )
            with mock.patch.object(capture_upstream, "_load_builder_module", return_value=module):
                result = capture_upstream.audit_txt_parity(
                    "build_mobile_adblock.py", snapshot, [{"file": "001.txt"}], root=root
                )
            self.assertEqual(result["status"], "exact_except_push_service_exclusions")
            self.assertEqual(result["source_count"], 1)
            self.assertEqual(result["excluded_push_lines"], 0)
            self.assertFalse((root / "rules/easylist-upstream.txt").exists())

    def test_easylist_audit_reconstructs_txt_without_shared_raw_snapshot_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            snapshot = root / "snapshot"
            (root / "rules").mkdir(parents=True)
            snapshot.mkdir()
            content = "||ads.example.com^\n"
            (snapshot / "001.txt").write_text(content, encoding="utf-8", newline="")
            module = SimpleNamespace(preserve_source_for_txt=lambda value: ("header\n" + value, 0))
            (root / "rules/easylist.txt").write_text("header\n" + content, encoding="utf-8", newline="")
            with mock.patch.object(capture_upstream, "_load_builder_module", return_value=module):
                result = capture_upstream.audit_txt_parity(
                    "build_easylist.py", snapshot, [{"file": "001.txt"}], root=root
                )
            self.assertEqual(result["status"], "exact")
            self.assertFalse((root / "rules/easylist-upstream.txt").exists())

    def test_easylist_audit_rejects_txt_that_differs_from_captured_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            snapshot = root / "snapshot"
            (root / "rules").mkdir(parents=True)
            snapshot.mkdir()
            (snapshot / "001.txt").write_text("||ads.example.com^\n", encoding="utf-8", newline="")
            (root / "rules/easylist.txt").write_text("header\n", encoding="utf-8", newline="")
            module = SimpleNamespace(preserve_source_for_txt=lambda value: ("header\n" + value, 0))
            with mock.patch.object(capture_upstream, "_load_builder_module", return_value=module):
                with self.assertRaises(RuntimeError):
                    capture_upstream.audit_txt_parity(
                        "build_easylist.py", snapshot, [{"file": "001.txt"}], root=root
                    )

    def test_archives_exact_response_and_returns_same_bytes(self):
        class FakeResponse:
            status=200; headers={"Content-Type":"text/plain"}
            def read(self): return b"||ads.example.com^\n"
            def getcode(self): return 200
            def geturl(self): return "https://example.com/list.txt"
            def close(self): pass
        with tempfile.TemporaryDirectory() as temp:
            records=[]
            wrapped=capture_upstream.make_capture_urlopen(lambda *a,**k:FakeResponse(),pathlib.Path(temp),records)
            response=wrapped("https://example.com/list.txt")
            self.assertEqual(response.read(),b"||ads.example.com^\n")
            self.assertEqual(response.status,200); self.assertEqual(len(records),1)
            archived=pathlib.Path(temp)/records[0]["file"]
            self.assertEqual(archived.read_bytes(),b"||ads.example.com^\n")
            self.assertEqual(records[0]["sha256"],__import__("hashlib").sha256(archived.read_bytes()).hexdigest())
    def test_loads_and_verifies_shared_snapshot_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            snapshot = root / "Sync-EasyList-123"
            snapshot.mkdir()
            source_url = "https://easylist.to/easylist/easylist.txt"
            data = b"||ads.example.com^\n"
            digest = __import__("hashlib").sha256(data).hexdigest()
            filename = f"001-{digest[:16]}.bin"
            (snapshot / filename).write_bytes(data)
            manifest = {
                "build_and_validation_passed": True,
                "response_count": 1,
                "responses": [{
                    "request_url": source_url + "?_sync=123",
                    "http_status": 200,
                    "file": filename,
                    "bytes": len(data),
                    "sha256": digest,
                }],
            }
            (snapshot / "manifest.json").write_text(
                __import__("json").dumps(manifest), encoding="utf-8"
            )

            overrides = capture_upstream.load_shared_snapshot_overrides(root)
            self.assertEqual(overrides, {source_url: data})

    def test_shared_snapshot_loader_ignores_unrelated_duplicate_urls(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            for index, data in enumerate((b"version one", b"version two"), start=1):
                snapshot = root / f"Sync-All-Sources-builder-{index}"
                snapshot.mkdir()
                filename = f"{index:03d}.bin"
                (snapshot / filename).write_bytes(data)
                manifest = {
                    "build_and_validation_passed": True,
                    "response_count": 1,
                    "responses": [{
                        "request_url": "https://example.org/shared-but-not-mobile.txt",
                        "http_status": 200,
                        "file": filename,
                        "bytes": len(data),
                        "sha256": __import__("hashlib").sha256(data).hexdigest(),
                    }],
                }
                (snapshot / "manifest.json").write_text(
                    __import__("json").dumps(manifest), encoding="utf-8"
                )
            self.assertEqual(capture_upstream.load_shared_snapshot_overrides(root), {})

    def test_shared_snapshot_loader_rejects_tampered_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            snapshot = root / "Sync-EasyList-123"
            snapshot.mkdir()
            data = b"changed"
            (snapshot / "001.bin").write_bytes(data)
            manifest = {
                "build_and_validation_passed": True,
                "response_count": 1,
                "responses": [{
                    "request_url": "https://easylist.to/easylist/easylist.txt",
                    "http_status": 200,
                    "file": "001.bin",
                    "bytes": len(data),
                    "sha256": "0" * 64,
                }],
            }
            (snapshot / "manifest.json").write_text(
                __import__("json").dumps(manifest), encoding="utf-8"
            )
            with self.assertRaisesRegex(RuntimeError, "integrity check failed"):
                capture_upstream.load_shared_snapshot_overrides(root)

    def test_shared_snapshot_loader_rejects_conflicting_versions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            source_url = "https://easylist.to/easylist/easylist.txt"
            for index, data in enumerate((b"version one", b"version two"), start=1):
                snapshot = root / f"Sync-EasyList-{index}"
                snapshot.mkdir()
                digest = __import__("hashlib").sha256(data).hexdigest()
                (snapshot / f"{index:03d}.bin").write_bytes(data)
                manifest = {
                    "build_and_validation_passed": True,
                    "response_count": 1,
                    "responses": [{
                        "request_url": source_url,
                        "http_status": 200,
                        "file": f"{index:03d}.bin",
                        "bytes": len(data),
                        "sha256": digest,
                    }],
                }
                (snapshot / "manifest.json").write_text(
                    __import__("json").dumps(manifest), encoding="utf-8"
                )
            with self.assertRaisesRegex(RuntimeError, "Conflicting shared snapshots"):
                capture_upstream.load_shared_snapshot_overrides(root)

    def test_local_snapshot_override_never_calls_network(self):
        with tempfile.TemporaryDirectory() as temp:
            records = []
            source_url = "https://easylist.to/easylist/easylist.txt"
            data = b"||same.example.com^\n"

            def unexpected_network(*args, **kwargs):
                raise AssertionError("network must not be used for a shared source snapshot")

            wrapped = capture_upstream.make_capture_urlopen(
                unexpected_network,
                pathlib.Path(temp),
                records,
                local_overrides={source_url: data},
            )
            response = wrapped(source_url + "?_sync=999")
            self.assertEqual(response.status, 200)
            self.assertEqual(response.read(), data)
            self.assertEqual(len(records), 1)
            archived = pathlib.Path(temp) / records[0]["file"]
            self.assertEqual(archived.read_bytes(), data)
            self.assertEqual(records[0]["sha256"], __import__("hashlib").sha256(data).hexdigest())

    def test_dependent_mobile_builds_require_the_expected_shared_snapshots(self):
        easylist_url = "https://easylist.to/easylist/easylist.txt"
        with self.assertRaisesRegex(RuntimeError, "required shared upstream snapshots are missing"):
            capture_upstream.require_shared_snapshot_sources(
                "build_mobile_adblock.py",
                {},
            )
        capture_upstream.require_shared_snapshot_sources(
            "build_mobile_adblock.py",
            {easylist_url: b"easylist"},
        )

    def test_non_200_is_not_archived(self):
        class FakeResponse:
            status=404; headers={}
            def read(self): return b"not found"
            def getcode(self): return 404
            def geturl(self): return "https://example.com/missing"
            def close(self): pass
        with tempfile.TemporaryDirectory() as temp:
            records=[]
            wrapped=capture_upstream.make_capture_urlopen(lambda *a,**k:FakeResponse(),pathlib.Path(temp),records)
            response=wrapped("https://example.com/missing")
            self.assertEqual(response.status,404); self.assertEqual(response.read(),b"not found")
            self.assertEqual(records,[])

    def test_rejects_incomplete_source_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(RuntimeError):
                capture_upstream.verify_snapshot_records(pathlib.Path(temp), [], 2)

    def test_rejects_tampered_source_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            (root / "001.bin").write_bytes(b"changed")
            record = {
                "http_status": 200, "file": "001.bin", "bytes": 7,
                "sha256": __import__("hashlib").sha256(b"original").hexdigest(),
            }
            with self.assertRaises(RuntimeError):
                capture_upstream.verify_snapshot_records(root, [record], 1)

    def test_accepts_complete_source_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            data = b"source rules\n"
            (root / "001.bin").write_bytes(data)
            record = {
                "http_status": 200, "file": "001.bin", "bytes": len(data),
                "sha256": __import__("hashlib").sha256(data).hexdigest(),
            }
            capture_upstream.verify_snapshot_records(root, [record], 1)

    def test_rejects_unexpected_extra_source_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            data = b"source rules\n"
            (root / "001.bin").write_bytes(data)
            record = {
                "http_status": 200, "file": "001.bin", "bytes": len(data),
                "sha256": __import__("hashlib").sha256(data).hexdigest(),
            }
            with self.assertRaises(RuntimeError):
                capture_upstream.verify_snapshot_records(root, [record], 0)

    def test_adguard_srs_audit_checks_exact_rebuilt_binary(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            snapshot = root / "snapshot"
            rules = root / "rules"
            snapshot.mkdir()
            rules.mkdir()
            (rules / "adguard.txt").write_text("upstream rules\n", encoding="utf-8")
            (rules / "adguard.srs").write_bytes(b"same-binary")

            def fake_converter(source, output):
                self.assertEqual(source.read_text(encoding="utf-8"), "upstream rules\n")
                output.write_bytes(b"same-binary")
                return 12

            report = capture_upstream.audit_converter_srs_parity(
                "build_adguard.py", snapshot, [], root=root, converter=fake_converter
            )
            self.assertEqual(report["status"], "exact_reproducible_binary")
            self.assertEqual(report["parsed_rule_count"], 12)

    def test_adguard_srs_audit_rejects_binary_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            snapshot = root / "snapshot"
            rules = root / "rules"
            snapshot.mkdir()
            rules.mkdir()
            (rules / "adguard.txt").write_text("upstream rules\n", encoding="utf-8")
            (rules / "adguard.srs").write_bytes(b"old-binary")

            def fake_converter(source, output):
                output.write_bytes(b"new-binary")
                return 12

            with self.assertRaises(RuntimeError):
                capture_upstream.audit_converter_srs_parity(
                    "build_adguard.py", snapshot, [], root=root, converter=fake_converter
                )

    def test_oisd_srs_audit_rebuilds_from_exact_captured_response(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            snapshot = root / "snapshot"
            rules = root / "rules"
            snapshot.mkdir()
            rules.mkdir()
            source_bytes = b"||ads.example.com^\n"
            source_file = snapshot / "001-source.bin"
            source_file.write_bytes(source_bytes)
            record = {
                "file": source_file.name,
                "bytes": len(source_bytes),
                "sha256": __import__("hashlib").sha256(source_bytes).hexdigest(),
                "http_status": 200,
            }
            (rules / "oisd-big.srs").write_bytes(b"oisd-binary")

            def fake_converter(source, output):
                self.assertEqual(source.read_text(encoding="utf-8"), "||ads.example.com^\n")
                output.write_bytes(b"oisd-binary")
                return 99

            report = capture_upstream.audit_converter_srs_parity(
                "build_oisd_big.py", snapshot, [record], root=root, converter=fake_converter
            )
            self.assertEqual(report["status"], "exact_reproducible_binary")
            self.assertEqual(report["parsed_rule_count"], 99)

    def test_exact_txt_audit_accepts_matching_source_reconstruction(self):
        capture_upstream._require_exact_text("source\n", "source\n", "fixture")

    def test_exact_txt_audit_rejects_missing_source_line(self):
        with self.assertRaises(RuntimeError):
            capture_upstream._require_exact_text("source\n", "source\nextra\n", "fixture")

    def test_exact_txt_audit_rejects_extra_prefix_and_missing_section(self):
        expected = "header\nsource A\nsource B\n"
        with self.assertRaises(RuntimeError):
            capture_upstream._require_exact_text("unexpected\n" + expected, expected, "fixture")
        with self.assertRaises(RuntimeError):
            capture_upstream._require_exact_text("header\nsource A\n", expected, "fixture")

    def test_source_url_is_used_before_an_imported_read_sources_helper(self):
        class Builder:
            SOURCE_URL = "https://example.org/easylist.txt"

            @staticmethod
            def read_sources(path):
                raise AssertionError("the imported YAML reader must not be called here")

        self.assertEqual(
            capture_upstream.source_pairs_for_builder("build_easylist.py", Builder),
            [("easylist", "https://example.org/easylist.txt")],
        )

    def test_zero_argument_builder_source_reader_is_supported(self):
        class Builder:
            @staticmethod
            def read_sources():
                return [("pro-plus", "https://example.org/pro-plus.txt")]

        self.assertEqual(
            capture_upstream.source_pairs_for_builder("build_hagezi.py", Builder),
            [("pro-plus", "https://example.org/pro-plus.txt")],
        )

    def test_snapshot_directories_are_unique_per_builder_in_one_batch(self):
        easylist = capture_upstream.snapshot_directory("Sync All Sources", "build_easylist.py", "123")
        mobile = capture_upstream.snapshot_directory("Sync All Sources", "build_mobile_adblock.py", "123")
        self.assertNotEqual(easylist, mobile)
        self.assertIn("build_easylist", easylist.as_posix())
        self.assertIn("build_mobile_adblock", mobile.as_posix())

    def test_manifest_filenames_are_stable_and_kebab_case(self):
        self.assertEqual(capture_upstream.manifest_filename("build_mobile_adblock.py"), "mobile-adblock.json")
        self.assertEqual(capture_upstream.manifest_filename("build_mobile_allowlist.py"), "mobile-allowlist.json")
        self.assertEqual(capture_upstream.manifest_filename("build_oisd_big.py"), "oisd-big.json")


if __name__=="__main__": unittest.main()

