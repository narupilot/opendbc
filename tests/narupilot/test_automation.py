"""Offline policy and API failure fixtures. The Git plumbing is covered by test_pipeline."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/narupilot"))
import developer_pr
import github_ops as gh
import intake
import pipeline
import release_controller as releases

BASE, HEAD, TRUST, MERGE, TREE = (k * 40 for k in "abcde")
REPO = {"full_name":gh.REPO}


def pull():
  return {"number":42, "state":"open", "draft":False, "user":{"login":"author"},
          "base":{"repo":REPO, "sha":BASE, "ref":"dev-source"},
          "head":{"repo":REPO, "sha":HEAD, "ref":"codex/work"}}


def ci(pr):
  return {"id":83, "head_sha":HEAD, "head_branch":"codex/work", "pull_requests":[copy.deepcopy(pr)],
          "workflow_id":gh.WORKFLOW, "path":gh.WORKFLOW_PATH, "event":"pull_request",
          "repository":REPO, "head_repository":REPO, "status":"completed", "conclusion":"success"}


def jobs():
  return [{"run_id":83, "head_sha":HEAD, "name":n, "conclusion":"success", "runner_name":"hosted",
           "steps":[{"conclusion":"success"}]} for n in sorted(gh.CHECKS)]


class Evidence(unittest.TestCase):
  def test_complete_matrix_and_latest_attempt(self):
    pr = pull()
    row = ci(pr)
    api = gh.GitHub()
    api.all = Mock(side_effect=[[row], jobs()])
    self.assertEqual(api.ci(HEAD, pr=pr), ("success", 83))
    for mutate in (lambda a:a.pop(), lambda a:a[0].update(conclusion="skipped"),
                   lambda a:a[0].update(steps=[]), lambda a:a[0].update(run_id=90),
                   lambda a:a[0].update(head_sha=BASE), lambda a:a[0].update(name=a[-1]["name"])):
      fixture = jobs()
      mutate(fixture)
      api.all = Mock(side_effect=[[row], fixture])
      with self.assertRaisesRegex(ValueError, "missing or failed"):
        api.ci(HEAD, pr=pr)
    for conclusion, expected in (("failure","failure"), ("cancelled","cancelled"), (None,"queued")):
      api.all = Mock(return_value=[row, dict(row,id=91,conclusion=conclusion,status="queued" if not conclusion else "completed")])
      self.assertEqual(api.ci(HEAD, pr=pr), (expected, 91))

  def test_wrong_workflow_fork_or_base(self):
    pr = pull()
    api = gh.GitHub()
    row = ci(pr)
    for fields in (dict(workflow_id=1),dict(path="copy.yml"),dict(head_repository={"full_name":"x/y"}),dict(head_sha=BASE)):
      api.all = Mock(return_value=[dict(row, **fields)])
      with self.assertRaisesRegex(ValueError, "untrusted CI"):
        api.ci(HEAD, pr=pr)
    pr["base"]["sha"] = TRUST
    api.all = Mock(return_value=[row])
    self.assertEqual(api.ci(HEAD, pr=pr)[0], "stale CI base/head")
    api.all = Mock(return_value=[dict(row, pull_requests=[])])
    self.assertNotEqual(api.ci(HEAD, pr=pr)[0], "success")

  def test_reviews_bind_exact_head_and_current_access(self):
    pr = pull()
    api = gh.GitHub()
    review = dict(state="APPROVED",user={"login":"reviewer","type":"User"},commit_id=HEAD)
    for perm, reviews, expected in (
      ("write",[review],True), ("read",[review],False),
      ("admin",[dict(review,commit_id=BASE)],False),
      ("admin",[dict(review,user={"login":"Author","type":"User"})],False),
      ("admin",[review,dict(review,state="DISMISSED")],False),
      ("admin",[review,dict(review,state="CHANGES_REQUESTED",user={"login":"r2"})],False),
    ):
      api.permission = Mock(return_value=perm)
      api.all = Mock(return_value=reviews)
      self.assertEqual(api.approved(pr),expected)

  def test_pagination_is_complete(self):
    api = gh.GitHub()
    api.api = Mock(return_value=[{"total_count":2, "jobs":[1]},{"total_count":2, "jobs":[2]}])
    self.assertEqual(api.all("x","jobs"),[1,2])
    api.api = Mock(return_value=[{"total_count":3, "jobs":[1]}])
    with self.assertRaisesRegex(ValueError, "truncated"):
      api.all("x","jobs")


class Merge(unittest.TestCase):
  def setUp(self):
    for m in (patch.object(gh,"trusted"), patch.object(gh,"oid",return_value=TRUST),
              patch.object(gh,"git",return_value=TREE.encode()), patch.object(gh.time,"sleep")):
      m.start()
      self.addCleanup(m.stop)
    self.api = Mock()
    self.api.ci.return_value = ("success",83)
    self.api.tip.side_effect = lambda ref: {"dev-source":BASE, "main-source":TRUST}[ref]
    self.pr = pull()
    self.graph = {"parents":[{"sha":BASE},{"sha":HEAD}],"tree":{"sha":TREE}}
    self.authorize = Mock()

  def merge(self):
    return gh.checked_merge(self.api,42,BASE,HEAD,self.authorize)

  def test_rechecks_after_transient_failures(self):
    self.api.api.side_effect = [self.pr,gh.APIError(405,"merge"),self.pr,gh.APIError(503,"merge"),
                                self.pr,{"merged":True,"sha":MERGE},self.graph]
    self.assertEqual(self.merge(),MERGE)
    self.assertEqual(self.authorize.call_count,3)
    writes = [c for c in self.api.api.call_args_list if len(c.args)>1]
    self.assertTrue(all(c.args[2] == {"merge_method":"merge","sha":HEAD} for c in writes))

  def test_lost_success_is_reconciled_without_second_merge(self):
    self.api.api.side_effect = [self.pr,gh.APIError(0,"merge"),dict(self.pr, merged=True,merge_commit_sha=MERGE),self.graph]
    self.assertEqual(self.merge(), MERGE)
    self.assertEqual(self.authorize.call_count,1)

  def test_stale_failed_or_forbidden_is_not_retried(self):
    moved = pull()
    moved["head"]["sha"] = TRUST
    self.api.api.side_effect = [self.pr,gh.APIError(409,"merge"),moved]
    with self.assertRaisesRegex(ValueError,"changed"):
      self.merge()
    self.api.api.side_effect = [self.pr,gh.APIError(403,"merge")]
    with self.assertRaises(gh.APIError):
      self.merge()
    self.api.api.side_effect = [self.pr]
    self.api.ci.return_value = ("failure", 83)
    with self.assertRaisesRegex(ValueError,"failure"):
      self.merge()
    self.api.api.side_effect = [dict(self.pr, mergeable=False)]
    with self.assertRaisesRegex(ValueError, "conflict"):
      self.merge()

  def test_unexpected_merge_result(self):
    for graph in (dict(self.graph, parents=[{"sha":HEAD}]),dict(self.graph,tree={"sha":BASE})):
      self.api.api.side_effect = [self.pr,{"merged":True,"sha":MERGE},graph]
      with self.assertRaisesRegex(ValueError,"unexpected protected"):
        self.merge()


class Classification(unittest.TestCase):
  def test_already_advanced_mirror_still_requires_review(self):
    current = json.dumps({"dev":{"base":BASE,"parent_source":BASE}})
    with patch.object(intake,"accepted_parent",return_value=TRUST),patch.object(intake,"pin_at",return_value=HEAD), \
         patch.object(intake,"remote_tip",return_value=HEAD),patch.object(intake,"ancestor",return_value=True), \
         patch.object(intake,"run",side_effect=[HEAD, MERGE, current]), \
         patch.object(intake,"scope",return_value={"safety":["opendbc/safety/a.h"]}) as scope:
      result = intake.discover(Path("."),dev_ref="origin/dev-source")
    self.assertFalse(result["changed"])
    self.assertTrue(result["pending"] and result["safety_review_required"])
    scope.assert_called_once_with(BASE,HEAD,None)

  def test_classification_no_rename_or_symlink_exception(self):
    self.assertEqual(intake.classify([{"filename":"docs/a.md","previous_filename":"opendbc/can/a.py"}])["safety"],["docs/a.md"])
    raw = b":000000 120000 0000 aaaa A\0docs/rename.md\0:100644 000000 1234 0000 D\0opendbc/car/fw_versions.py\0"
    with patch.object(intake,"run"),patch.object(intake.subprocess,"check_output",return_value=raw):
      self.assertEqual(set(intake.scope(BASE,HEAD)),{"unknown","identity"})
    for name in ("other","safety","control","vehicle","protocol","operations"):
      self.assertNotEqual(intake.category(name),"documentation")

  def test_operational_and_mixed_changes_do_not_auto_merge(self):
    meta = b"100644 blob "+HEAD.encode()
    old = {"ROADMAP.md":b"100644 blob "+BASE.encode()}
    for changes, expected in (({"ROADMAP.md":meta},"documentation"), ({"ROADMAP.md":b"120000 blob x"},None),
                              ({"scripts/narupilot/info.md":meta},None),({"docs/operations.md":meta},None),
                              ({"narupilot/patches/dev.series":meta},"product"),
                              ({"narupilot/patches/stable.series":meta},None),
                              ({"opendbc/code.py":meta},None),
                              ({"opendbc/code.py":meta,"narupilot/patches/catalog.json":meta,".github/workflows/id":meta},None)):
      with patch.object(developer_pr,"files",side_effect=[old,{**old,**changes}]),patch.object(developer_pr,"ancestor",return_value=True):
        self.assertEqual(developer_pr.kind(BASE,HEAD),expected)

  def test_parent_rechecked_just_before_merge(self):
    pr = pull()
    plan = dict(head=HEAD, prior=HEAD, base=BASE, ref=pr["head"]["ref"], kind="intake",
                snapshot={"changed":False,"source_sha":TRUST},review=True)
    api = Mock()
    api.approved.return_value = False
    with patch.object(pipeline,"live"),patch.object(pipeline,"ancestor",return_value=True), \
         patch.object(pipeline.subprocess,"check_output",return_value=b"{}") as current:
      with self.assertRaisesRegex(ValueError,"parent, mirror"):
        pipeline.authorize(api,plan,pr)
      current.return_value = json.dumps(plan["snapshot"]).encode()
      with self.assertRaisesRegex(ValueError,"independent"):
        pipeline.authorize(api,plan,pr)


class Release(unittest.TestCase):
  def test_new_source_needs_actual_accepted_pair(self):
    for data in (dict(changed=True,pending=False),dict(pending=True,changed=False),
                 dict(pending=False,changed=False,source_sha=BASE)):
      payload = dict({"source_sha":HEAD,"opendbc_sha":BASE},**data)
      with patch.object(releases.subprocess,"check_output",return_value=json.dumps(payload).encode()):
        with self.assertRaisesRegex(ValueError,"accepted parent"):
          releases.check_parent("dev",HEAD,BASE)
    with patch.object(releases,"run",return_value=json.dumps({"source_sha":BASE,"channel":"stable"})):
      with self.assertRaisesRegex(ValueError,"Stable"):
        releases.check_parent("stable",HEAD,BASE)

  def test_no_publication_without_current_source_ci(self):
    api = Mock()
    api.tip.return_value = HEAD
    with patch.object(releases,"trusted"),patch.object(releases,"ensure_contract"),patch.object(releases,"oid",return_value=HEAD):
      for state in ("awaiting CI", "failure", "cancelled", "queued"):
        api.ci.return_value = (state,83)
        with self.assertRaisesRegex(ValueError,"source CI"):
          releases.check_source(api,"dev-source",HEAD)
      api.ci.return_value = ("success",83)
      with self.assertRaisesRegex(ValueError,"wrong or superseded"):
        releases.check_source(api,"dev-source",HEAD,dict(ci(pull()),event="push",head_branch="dev-source",id=2))

  def test_existing_immutable_product_verification_has_no_new_publish(self):
    with patch.object(releases,"trusted"),patch.object(releases,"oid",return_value=HEAD), \
         patch.object(releases,"replay",return_value={"source":HEAD}), \
         patch.object(releases.publish,"verify_existing",return_value="same-tag"), \
         patch.object(releases.publish,"execute") as write:
      api = Mock()
      api.tip.return_value = HEAD
      releases.publish_channel(api,"dev")
      write.assert_not_called()


if __name__ == "__main__":
  unittest.main()
