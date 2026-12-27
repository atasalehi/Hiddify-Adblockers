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
LATEST_MAIN_REF = "${{ github.event_name == 'workflow_run' && 'main' || github.event_name == 'pull_request' && format('refs/pull/{0}/head', github.event.pull_request.number) || github.ref }}"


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

    def test_upstream_audit_push_trigger_is_main_only(self):
        workflow = load_workflow("audit-upstream-sources.yml")
        push = workflow["on"]["push"]
        self.assertEqual(push.get("branches"), ["main"])
        self.assertIn("config/sources/*.yaml", push.get("paths", []))

    def test_upstream_audit_waits_for_all_noncompleted_mirror_runs(self):
        workflow = load_workflow("audit-upstream-sources.yml")
        wait_step = next(
            step for step in workflow["jobs"]["audit"]["steps"]
            if step.get("name") == "Wait for mirrors and generated-output publication to settle"
        )
        command = wait_step.get("run", "")
        self.assertIn('select(.status != "completed")', command)
        self.assertIn('startswith(".github/workflows/sync-")', command)
        self.assertIn('. == ".github/workflows/test-output-publish.yml"', command)
        self.assertIn("Timed out waiting", command)

    def test_source_sync_workflows_are_restricted_to_main(self):
        sync_paths = sorted(WORKFLOW_DIR.glob("sync-*.yml"))
        self.assertEqual(len(sync_paths), len(SYNC_WORKFLOWS))
        dependent_mobile_workflows = {
            "sync-mobile-abp-auxiliary.yml",
            "sync-mobile-adblock.yml",
        }

        for path in sync_paths:
            with self.subTest(workflow=path.name):
                workflow = load_workflow(path.name)
                events = workflow.get("on", {})
                build_job = workflow["jobs"]["build"]
                self.assertIn("github.ref == 'refs/heads/main'", build_job.get("if", ""))

                if path.name in dependent_mobile_workflows:
                    self.assertNotIn("push", events)
                    self.assertNotIn("schedule", events)
                    self.assertNotIn("workflow_dispatch", events)
                    workflow_run = events.get("workflow_run", {})
                    self.assertEqual(workflow_run.get("branches"), ["main"])
                    self.assertIn(
                        "github.event.workflow_run.head_branch == 'main'",
                        build_job.get("if", ""),
                    )
                else:
                    self.assertEqual(events.get("push", {}).get("branches"), ["main"])


    def test_mobile_sources_refresh_in_dependency_order(self):
        auxiliary = load_workflow("sync-mobile-abp-auxiliary.yml")
        auxiliary_trigger = auxiliary["on"]["workflow_run"]
        self.assertEqual(auxiliary_trigger.get("workflows"), ["Sync EasyList"])
        self.assertEqual(auxiliary_trigger.get("types"), ["completed"])
        self.assertEqual(auxiliary_trigger.get("branches"), ["main"])
        auxiliary_guard = auxiliary["jobs"]["build"].get("if", "")
        self.assertIn("github.event.workflow_run.conclusion == 'success'", auxiliary_guard)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", auxiliary_guard)

        mobile = load_workflow("sync-mobile-adblock.yml")
        mobile_trigger = mobile["on"]["workflow_run"]
        self.assertEqual(mobile_trigger.get("workflows"), ["Sync Mobile ABP Auxiliary"])
        self.assertEqual(mobile_trigger.get("types"), ["completed"])
        self.assertEqual(mobile_trigger.get("branches"), ["main"])
        mobile_guard = mobile["jobs"]["build"].get("if", "")
        self.assertIn("github.event.workflow_run.conclusion == 'success'", mobile_guard)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", mobile_guard)

    def test_mobile_refreshes_reuse_parent_workflow_snapshots(self):
        easylist = load_workflow("sync-easylist.yml")
        easylist_paths = easylist["on"]["push"]["paths"]
        for path in (
            "config/sources/mobile-adblock.yaml",
            "config/sources/mobile-abp-auxiliary.yaml",
            "scripts/build_mobile_adblock.py",
            "scripts/build_mobile_abp_auxiliary.py",
            ".github/workflows/sync-mobile-adblock.yml",
            ".github/workflows/sync-mobile-abp-auxiliary.yml",
        ):
            self.assertIn(path, easylist_paths)

        auxiliary = load_workflow("sync-mobile-abp-auxiliary.yml")
        mobile = load_workflow("sync-mobile-adblock.yml")
        for workflow, source_name, step_name in (
            (auxiliary, "Sync EasyList", "Download exact EasyList source snapshot"),
            (mobile, "Sync Mobile ABP Auxiliary", "Download exact EasyList and ABP source snapshots"),
        ):
            with self.subTest(workflow=workflow["name"]):
                self.assertEqual(workflow["on"]["workflow_run"]["workflows"], [source_name])
                self.assertEqual(workflow["permissions"]["actions"], "read")
                self.assertEqual(workflow["permissions"]["contents"], "write")
                download = next(
                    step for step in workflow["jobs"]["build"]["steps"]
                    if step.get("name") == step_name
                )
                self.assertEqual(
                    download.get("uses"),
                    "actions/download-artifact@37930b1c2abaa49bbe596cd826c3c89aef350131",
                )
                self.assertEqual(download["with"]["run-id"], "${{ github.event.workflow_run.id }}")
                self.assertEqual(download["with"]["github-token"], "${{ github.token }}")
                restore = next(
                    step for step in workflow["jobs"]["build"]["steps"]
                    if step.get("name", "").startswith("Restore verified")
                )
                self.assertIn(".upstream-snapshots", restore["run"])

    def test_srs_compatibility_runs_after_every_srs_producing_sync(self):
        self.assert_post_sync_validation(
            "validate-srs-compatibility.yml",
            SRS_WORKFLOWS,
            "compatibility",
        )

    def test_srs_post_sync_validations_use_independent_concurrency_groups(self):
        workflow = load_workflow("validate-srs-compatibility.yml")
        group = workflow.get("concurrency", {}).get("group", "")
        self.assertIn("github.event_name == 'workflow_run'", group)
        self.assertIn("github.event.workflow_run.id", group)
        self.assertIn("'manual'", group)


if __name__ == "__main__":
    unittest.main()
