import pathlib
import unittest

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / ".github" / "workflows"

SYNC_WORKFLOWS = ["Sync All Sources"]
SRS_WORKFLOWS = SYNC_WORKFLOWS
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

    def test_all_sources_use_one_scheduled_atomic_sync_workflow(self):
        sync_paths = sorted(WORKFLOW_DIR.glob("sync-*.yml"))
        self.assertEqual([path.name for path in sync_paths], ["sync-all-sources.yml"])
        workflow = load_workflow("sync-all-sources.yml")
        events = workflow.get("on", {})
        self.assertEqual(events.get("push", {}).get("branches"), ["main"])
        self.assertEqual(events.get("schedule"), [{"cron": "0 */2 * * *"}])
        self.assertIn("workflow_dispatch", events)
        self.assertEqual(workflow["concurrency"]["group"], "atomic-all-source-refresh")
        job = workflow["jobs"]["build-and-publish"]
        self.assertIn("github.ref == 'refs/heads/main'", job.get("if", ""))
        publish = next(step for step in job["steps"] if step.get("name") == "Publish all generated outputs in one commit")
        self.assertIn('git add rules/*.txt rules/*.srs rules/manifests/*.json', publish["run"])
        self.assertIn('git push origin HEAD:main', publish["run"])
        self.assertIn("BASE_SHA", publish["run"])

    def test_mobile_sources_refresh_in_dependency_order(self):
        workflow = load_workflow("sync-all-sources.yml")
        steps = workflow["jobs"]["build-and-publish"]["steps"]
        names = [step.get("name") for step in steps]
        easylist = names.index("Build EasyList shared snapshot")
        auxiliary = names.index("Build Mobile ABP Auxiliary from shared EasyList generation")
        mobile = names.index("Build Mobile Adblock from shared EasyList and ABP generations")
        self.assertLess(easylist, auxiliary)
        self.assertLess(auxiliary, mobile)
        self.assertIn("GITHUB_EVENT_NAME=workflow_run", steps[auxiliary]["run"])
        self.assertIn("GITHUB_EVENT_NAME=workflow_run", steps[mobile]["run"])

    def test_mobile_refreshes_reuse_parent_workflow_snapshots(self):
        workflow = load_workflow("sync-all-sources.yml")
        steps = workflow["jobs"]["build-and-publish"]["steps"]
        commands = [step.get("run", "") for step in steps]
        self.assertTrue(any("scripts/build_easylist.py" in command for command in commands))
        self.assertTrue(any("scripts/build_mobile_abp_auxiliary.py" in command for command in commands))
        self.assertTrue(any("scripts/build_mobile_adblock.py" in command for command in commands))
        capture = (ROOT / "scripts/capture_upstream.py").read_text(encoding="utf-8")
        self.assertIn("load_shared_snapshot_overrides", capture)
        self.assertIn("snapshot_directory(workflow, builder.name, run_id)", capture)
        self.assertIn("safe_builder", capture)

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
