import pathlib
import unittest

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / ".github" / "workflows"

SYNC_WORKFLOWS = [
    "Sync AdGuard",
    "Sync EasyList",
    "Sync GoodbyeAds",
    "Sync HaGeZi",
    "Sync Mobile ABP Auxiliary",
    "Sync Mobile Adblock",
    "Sync OISD Big",
    "Sync ShadowWhisperer",
    "Sync uBlock Origin uAssets",
]
SRS_WORKFLOWS = [
    name for name in SYNC_WORKFLOWS
    if name != "Sync Mobile ABP Auxiliary"
]
LATEST_MAIN_REF = "${{ github.event_name == 'workflow_run' && 'main' || github.ref }}"


def load_workflow(filename):
    return yaml.load(
        (WORKFLOW_DIR / filename).read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )


class PostSyncCITests(unittest.TestCase):
    def assert_post_sync_validation(self, filename, expected_workflows, job_name):
        workflow = load_workflow(filename)
        events = workflow.get("on", {})
        trigger = events.get("workflow_run")

        self.assertIsInstance(trigger, dict, filename)
        self.assertEqual(trigger.get("workflows"), expected_workflows)
        self.assertEqual(trigger.get("types"), ["completed"])
        self.assertEqual(trigger.get("branches"), ["main"])

        job = workflow["jobs"][job_name]
        self.assertIn(
            "github.event.workflow_run.conclusion == 'success'",
            job.get("if", ""),
        )
        checkout = next(
            step for step in job["steps"]
            if step.get("uses", "").startswith("actions/checkout@")
        )
        self.assertEqual(checkout.get("with", {}).get("ref"), LATEST_MAIN_REF)

    def test_output_and_manifest_validation_runs_after_every_successful_sync(self):
        self.assert_post_sync_validation(
            "test-output-publish.yml",
            SYNC_WORKFLOWS,
            "unit-tests",
        )
        paths = load_workflow("test-output-publish.yml")["on"]["push"]["paths"]
        self.assertIn("tests/test_ci_post_sync.py", paths)

    def test_srs_compatibility_runs_after_every_srs_producing_sync(self):
        self.assert_post_sync_validation(
            "validate-srs-compatibility.yml",
            SRS_WORKFLOWS,
            "compatibility",
        )


if __name__ == "__main__":
    unittest.main()
