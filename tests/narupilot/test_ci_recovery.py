import copy
import unittest
from unittest.mock import patch

from scripts.narupilot import ci_recovery as ci

TRUSTED = "a"*40
HEAD = "b"*40
BASE = "c"*40
ENV = {"GITHUB_REPOSITORY": ci.REPO, "GITHUB_REF": "refs/heads/main-source",
       "GITHUB_EVENT_NAME": "workflow_run"}


class FakeAPI:
  def __init__(self):
    ref = {"number": 12, "head": {"sha": HEAD, "ref": "feature"},
           "base": {"sha": BASE, "ref": "dev-source"}}
    self.run = {"id": 123, "workflow_id": ci.WORKFLOW, "path": ci.WORKFLOW_PATH,
                "event": "pull_request", "status": "completed", "conclusion": "failure",
                "run_attempt": 1, "head_sha": HEAD, "check_suite_id": 456,
                "repository": {"full_name": ci.REPO}, "head_repository": {"full_name": ci.REPO},
                "pull_requests": [ref]}
    self.event = {"action": "completed", "repository": {"full_name": ci.REPO},
                  "workflow_run": copy.deepcopy(self.run)}
    self.pr = {"state": "open", "head": {"sha": HEAD, "ref": "feature", "repo": {"full_name": ci.REPO}},
               "base": {"sha": BASE, "ref": "dev-source", "repo": {"full_name": ci.REPO}}}
    self.jobs = [
      {"run_id": 123, "head_sha": HEAD, "name": "verify", "status": "completed",
       "conclusion": "success", "runner_name": "hosted", "steps": [{"conclusion": "success"}]},
      {"run_id": 123, "head_sha": HEAD, "name": "suite (regular, ubuntu-24.04)",
       "status": "completed", "conclusion": "failure", "runner_name": "", "runner_id": 0,
       "steps": [], "labels": ["ubuntu-24.04"],
       "check_run_url": "https://api.github.com/repos/narupilot/opendbc/check-runs/789"},
      {"run_id": 123, "head_sha": HEAD, "name": ci.GATE, "status": "completed",
       "conclusion": "failure", "runner_name": "hosted", "steps": [{"conclusion": "failure"}]}]
    self.history = [self.run]
    self.annotations = [{"annotation_level": "failure", "message": ci.MISSING_RUNNER}]
    self.files = {}
    self.branch = TRUSTED
    self.source_branch = BASE
    self.posts = []
    self.check = {"id": 789, "name": self.jobs[1]["name"], "status": "completed",
                  "conclusion": "failure", "head_sha": HEAD, "check_suite": {"id": 456}}

  def request(self, path, method="GET"):
    if method == "POST":
      self.posts.append(path)
      return {}
    if path == "branches/main-source":
      return {"commit": {"sha": self.branch}}
    if path == "branches/dev-source":
      return {"commit": {"sha": self.source_branch}}
    if path == f"actions/workflows/{ci.WORKFLOW}":
      return {"id": ci.WORKFLOW, "path": ci.WORKFLOW_PATH, "state": "active"}
    if path == "git/commits/"+"f"*40:
      return {"parents":[{"sha":TRUSTED},{"sha":HEAD}], "tree":{"sha":"1"*40}}
    if path == "git/commits/"+HEAD:
      return {"tree":{"sha":"1"*40}}
    if path == "actions/runs/123":
      return copy.deepcopy(self.run)
    if path == "pulls/12":
      return self.pr
    if path.startswith("contents/"):
      ref = path.split("?ref=")[1]
      return {"type": "file", "sha": self.files.get(ref, "d"*40)}
    if path == "check-runs/789":
      return self.check
    raise AssertionError(path)

  def pages(self, path, field=None):
    if path.startswith(f"actions/workflows/{ci.WORKFLOW}/runs?"):
      return self.history
    if path == "check-runs/789/annotations":
      return self.annotations
    if path.startswith("actions/runs/123/attempts/"):
      return self.jobs
    raise AssertionError(path)


class RecoveryTest(unittest.TestCase):
  def setUp(self):
    self.api = FakeAPI()
    self.git = patch.object(ci.subprocess, "check_output", return_value=TRUSTED+"\n")
    self.git.start()
    self.addCleanup(self.git.stop)

  def recover(self):
    return ci.recover(self.api, self.api.event, TRUSTED, ENV)

  def assert_blocked(self):
    with self.assertRaises(ci.Blocked):
      self.recover()
    self.assertEqual(self.api.posts, [])

  def test_retries_only_failed_jobs_and_dependents(self):
    self.assertEqual(self.recover(), (123, 2, 1))
    self.assertEqual(self.api.posts, ["actions/runs/123/rerun-failed-jobs"])

  def test_historical_base_needs_checkout_proof_against_live_test_merge(self):
    self.api.source_branch = TRUSTED
    self.assert_blocked()
    self.api.pr["merge_commit_sha"] = "f"*40
    self.assert_blocked()
    self.api.jobs[0]["steps"][0]["name"] = "Verify PR checkout "+"f"*40
    self.assertEqual(self.recover(), (123, 2, 1))
    self.api.posts.clear()
    self.api.source_branch = "e"*40
    self.assert_blocked()

  def test_manual_second_attempt_can_retry_once(self):
    self.api.run["run_attempt"] = self.api.event["workflow_run"]["run_attempt"] = 2
    self.assertEqual(self.recover(), (123, 3, 1))

  def test_attempt_limit(self):
    self.api.run["run_attempt"] = self.api.event["workflow_run"]["run_attempt"] = 3
    self.assert_blocked()

  def test_actual_failure_and_cancellation(self):
    for conclusion in ("failure", "cancelled", "timed_out", "action_required"):
      with self.subTest(conclusion=conclusion):
        self.api = FakeAPI()
        self.api.jobs[1].update(conclusion=conclusion, runner_name="hosted", runner_id=1,
                                steps=[{"conclusion": "failure"}])
        self.assert_blocked()

  def test_unassigned_requires_official_annotation_and_suite(self):
    self.api.annotations = [{"message": "some other failure"}]
    self.assert_blocked()
    self.api = FakeAPI()
    self.api.check["check_suite"]["id"] = 999
    self.assert_blocked()
    self.api = FakeAPI()
    self.api.jobs[1]["labels"] = ["self-hosted"]
    self.assert_blocked()

  def test_cancelled_unassigned_requires_exact_failure_annotation_and_full_rerun(self):
    self.api.jobs[1]["conclusion"] = self.api.check["conclusion"] = "cancelled"
    self.assertEqual(self.recover(), (123, 2, 1))
    self.assertEqual(self.api.posts, ["actions/runs/123/rerun"])
    self.api = FakeAPI()
    self.api.jobs[1]["conclusion"] = self.api.check["conclusion"] = "cancelled"
    self.api.annotations = [{"annotation_level": "notice", "message": ci.MISSING_RUNNER}]
    self.assert_blocked()

  def test_source_push_and_dispatch(self):
    for event in ("push", "workflow_dispatch"):
      with self.subTest(event=event):
        self.api = FakeAPI()
        for run in (self.api.run, self.api.event["workflow_run"]):
          run.update(event=event, head_branch="dev-source", pull_requests=[])
        self.api.source_branch = HEAD
        self.assertEqual(self.recover(), (123, 2, 1))
        self.api.posts.clear()
        self.api.source_branch = BASE
        self.assert_blocked()

  def test_unprotected_source_and_newer_source_run(self):
    for run in (self.api.run, self.api.event["workflow_run"]):
      run.update(event="push", head_branch="feature", pull_requests=[])
    self.assert_blocked()
    for run in (self.api.run, self.api.event["workflow_run"]):
      run["head_branch"] = "dev-source"
    self.api.source_branch = HEAD
    newer = copy.deepcopy(self.api.run)
    newer.update(id=124, event="workflow_dispatch")
    self.api.history.append(newer)
    self.assert_blocked()

  def test_stale_or_closed_pr(self):
    for change in ("head", "base", "closed"):
      with self.subTest(change=change):
        self.api = FakeAPI()
        if change == "closed":
          self.api.pr["state"] = "closed"
        else:
          self.api.pr[change]["sha"] = "e"*40
        self.assert_blocked()

  def test_untrusted_workflow_and_newer_run(self):
    self.api.files[HEAD] = "e"*40
    self.assert_blocked()
    self.api = FakeAPI()
    newer = copy.deepcopy(self.api.run)
    newer["id"] = 124
    self.api.history.append(newer)
    self.assert_blocked()

  def test_changed_trusted_branch_and_context(self):
    self.api.branch = "e"*40
    self.assert_blocked()
    with self.assertRaises(ci.Blocked):
      ci.recover(self.api, self.api.event, TRUSTED, dict(ENV, GITHUB_REPOSITORY="other/repo"))

  def test_gate_and_real_failure_are_required(self):
    self.api.jobs.pop()
    self.assert_blocked()
    self.api = FakeAPI()
    self.api.jobs[0]["conclusion"] = "failure"
    self.assert_blocked()
    self.api = FakeAPI()
    self.api.jobs[1]["conclusion"] = "cancelled"
    self.assert_blocked()

  def test_verify_unassigned_can_explain_skipped_suite(self):
    self.api.jobs[1]["name"] = "verify"
    self.api.jobs.pop(0)
    self.api.check["name"] = "verify"
    self.api.jobs.insert(1, {"run_id": 123, "head_sha": HEAD, "name": "suite (regular, ubuntu-24.04)",
                              "status": "completed", "conclusion": "skipped"})
    self.assertEqual(self.recover(), (123, 2, 1))

  def test_unexplained_skip_and_wrong_event(self):
    self.api.jobs[0]["conclusion"] = "skipped"
    self.assert_blocked()
    self.api = FakeAPI()
    self.api.event["workflow_run"]["event"] = "push"
    self.assert_blocked()

  def test_historical_real_failure_blocks_manual_retry(self):
    self.api.run["run_attempt"] = self.api.event["workflow_run"]["run_attempt"] = 2
    original = self.api.pages

    def pages(path, field=None):
      jobs = original(path, field)
      if "/attempts/1/jobs" in path:
        jobs = copy.deepcopy(jobs)
        jobs[1].update(runner_name="hosted", runner_id=1, steps=[{"conclusion": "failure"}])
      return jobs
    self.api.pages = pages
    self.assert_blocked()
