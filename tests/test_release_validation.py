import hashlib
import json
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from validate_release_inputs import (
    validate_artifacts_and_manifests,
    validate_source_licenses,
    validate_release_inputs,
    validate_release_tag,
)


class ReleaseInputValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self._make_valid_fixture()

    def tearDown(self):
        self.temp.cleanup()

    def _make_valid_fixture(self):
        rules = self.root / "rules"
        manifests_dir = rules / "manifests"
        manifests_dir.mkdir(parents=True)
        artifacts = []
        outputs_by_manifest = [[] for _ in range(9)]

        for index in range(7):
            relative = f"rules/list-{index}.txt"
            content = f"txt fixture {index}\n".encode()
            (self.root / relative).write_bytes(content)
            artifacts.append({"path": relative, "format": "txt"})
            outputs_by_manifest[index % 9].append({
                "path": relative,
                "sha256": hashlib.sha256(content).hexdigest(),
            })

        for index in range(8):
            relative = f"rules/list-{index}.srs"
            content = f"srs fixture {index}".encode()
            (self.root / relative).write_bytes(content)
            artifacts.append({"path": relative, "format": "srs"})
            outputs_by_manifest[(index + 7) % 9].append({
                "path": relative,
                "sha256": hashlib.sha256(content).hexdigest(),
            })

        (rules / "index.json").write_text(
            json.dumps({"artifacts": artifacts}), encoding="utf-8"
        )
        manifest_specs = [
            ("adguard.json", "adguard", ["fixture"]),
            ("easylist.json", "easylist", ["fixture"]),
            ("goodbyeads.json", "goodbyeads", ["fixture"]),
            ("hagezi.json", "hagezi", ["fixture"]),
            ("mobile-adblock.json", "mobile-adblock", ["fixture"]),
            ("mobile-abp-auxiliary.json", "mobile-abp-auxiliary", ["fixture"]),
            ("oisd-big.json", "oisd-big", ["fixture"]),
            ("shadowwhisperer.json", "shadowwhisperer", ["Ads", "Tracking"]),
            ("ublockorigin.json", "ublockorigin", ["one.txt", "two.txt"]),
        ]
        for index, (filename, _collection, source_ids) in enumerate(manifest_specs):
            (manifests_dir / filename).write_text(
                json.dumps({
                    "upstream": {
                        "sources": [
                            {"id": source_id, "url": "https://example.com/list.txt"}
                            for source_id in source_ids
                        ],
                        **({"git_repository": "uBlockOrigin/uAssets"} if _collection == "ublockorigin" else {}),
                    },
                    "validation": {"outputs": outputs_by_manifest[index]},
                }),
                encoding="utf-8",
            )
        license_specs = [
            ("adguard", "fixture"), ("easylist", "fixture"),
            ("goodbyeads", "fixture"), ("hagezi", "fixture"),
            ("mobile-adblock", "fixture"), ("mobile-abp-auxiliary", "fixture"),
            ("oisd-big", "fixture"), ("shadowwhisperer", "Ads"),
            ("shadowwhisperer", "Tracking"),
            ("ublockorigin", "uassets-filters-recursive"),
        ]
        license_sources = [{
            "id": source_id,
            "collection": collection,
            "url": "https://example.com/list.txt",
            "upstream": "uBlockOrigin/uAssets" if collection == "ublockorigin" else "fixture",
            "review_status": "verified",
            "spdx": "MIT",
            "license_url": "https://example.com/LICENSE",
        } for collection, source_id in license_specs]
        licenses = {
            "verified_count": len(license_sources),
            "review_required_count": 0,
            "sources": license_sources,
        }
        docs = self.root / "docs"
        docs.mkdir()
        (docs / "license-review.json").write_text(
            json.dumps(licenses), encoding="utf-8"
        )


    def test_every_workflow_configures_sha256_before_checkout(self):
        workflow_dir = ROOT / ".github/workflows"
        for path in sorted(workflow_dir.glob("*.yml")):
            content = path.read_text(encoding="utf-8")
            if "uses: actions/checkout@" not in content:
                continue
            with self.subTest(workflow=path.name):
                setup = content.find("git config --global init.defaultObjectFormat sha256")
                checkout = content.find("uses: actions/checkout@")
                self.assertGreaterEqual(setup, 0, "missing SHA-256 Git setup")
                self.assertLess(setup, checkout, "SHA-256 Git setup must precede checkout")

    def test_semver_release_tags_are_accepted(self):
        for tag in ("v0.0.0", "v1.2.3", "v1.2.3-rc.1", "v1.2.3-rc.1+build.7"):
            with self.subTest(tag=tag):
                self.assertEqual(validate_release_tag(tag), tag)

    def test_malformed_semver_release_tags_are_rejected(self):
        for tag in ("1.2.3", "v01.2.3", "v1.2", "v1.2.3-", "v1.2.3-a..b",
                    "v1.2.3-01", "v1.2.3+meta..data", "v1.2.3; echo unsafe"):
            with self.subTest(tag=tag):
                with self.assertRaisesRegex(RuntimeError, "Invalid release tag"):
                    validate_release_tag(tag)

    def test_valid_artifact_index_and_manifests_pass(self):
        summary = validate_artifacts_and_manifests(self.root)
        self.assertEqual(summary["indexed_artifacts"], 15)
        self.assertEqual(summary["txt_artifacts"], 7)
        self.assertEqual(summary["srs_artifacts"], 8)
        self.assertEqual(summary["manifests"], 9)
        self.assertEqual(summary["checked_hashes"], 15)


    def test_source_url_must_match_upstream_manifest(self):
        path = self.root / "docs/license-review.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["sources"][0]["url"] = "https://example.com/old-source.txt"
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "URL differs from source manifest"):
            validate_source_licenses(self.root)

    def test_ublock_repository_must_match_upstream_manifest(self):
        path = self.root / "docs/license-review.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        row = next(item for item in data["sources"] if item["collection"] == "ublockorigin")
        row["upstream"] = "someone/else"
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "repository differs from uBlock manifest"):
            validate_source_licenses(self.root)

    def test_valid_license_inventory_passes(self):
        summary = validate_source_licenses(self.root)
        self.assertEqual(summary, {
            "license_sources": 10,
            "verified_licenses": 10,
            "review_required_licenses": 0,
        })

    def test_hash_mismatch_is_rejected(self):
        manifest = self.root / "rules/manifests/adguard.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["validation"]["outputs"][0]["sha256"] = "0" * 64
        manifest.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "SHA-256 mismatch"):
            validate_artifacts_and_manifests(self.root)

    def test_duplicate_index_paths_are_rejected(self):
        index_path = self.root / "rules/index.json"
        data = json.loads(index_path.read_text(encoding="utf-8"))
        data["artifacts"].append(data["artifacts"][0])
        index_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "Duplicate indexed"):
            validate_artifacts_and_manifests(self.root)

    def test_path_traversal_is_rejected(self):
        index_path = self.root / "rules/index.json"
        data = json.loads(index_path.read_text(encoding="utf-8"))
        data["artifacts"][0]["path"] = "../outside.txt"
        index_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "Unsafe relative path"):
            validate_artifacts_and_manifests(self.root)

    def test_missing_manifest_is_rejected(self):
        (self.root / "rules/manifests/adguard.json").unlink()
        with self.assertRaisesRegex(RuntimeError, "Expected 9 source manifests"):
            validate_artifacts_and_manifests(self.root)

    def test_unreviewed_license_is_reported_without_blocking_validation(self):
        path = self.root / "docs/license-review.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["verified_count"] = 9
        data["review_required_count"] = 1
        data["sources"][0]["review_status"] = "review_required"
        data["sources"][0].pop("spdx")
        data["sources"][0].pop("license_url")
        path.write_text(json.dumps(data), encoding="utf-8")
        summary = validate_source_licenses(self.root)
        self.assertEqual(summary["verified_licenses"], 9)
        self.assertEqual(summary["review_required_licenses"], 1)

    def test_inconsistent_license_counters_are_rejected(self):
        path = self.root / "docs/license-review.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["verified_count"] = 99
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "verified_count"):
            validate_source_licenses(self.root)

    def test_all_release_inputs_pass_together(self):
        summary = validate_release_inputs(self.root)
        self.assertEqual(summary["checked_hashes"], 15)
        self.assertEqual(summary["verified_licenses"], 10)
        self.assertEqual(summary["review_required_licenses"], 0)


if __name__ == "__main__":
    unittest.main()
