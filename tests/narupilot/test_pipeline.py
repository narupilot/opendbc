"""Exercise the rolling proposal logic against small local Git objects."""
import copy
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts/narupilot"
sys.path.insert(0, str(SCRIPTS))
import pipeline
import channel_index
import patch_stack as stack
import prepare_update as prep
import publish


class FakeAPI:
  def __init__(self):
    self.rows = {}
    self.writes = []
    self.reviews = {}

  def all(self, path):
    if "/reviews" in path:
      return self.reviews.get(int(path.split("/")[1]), [])
    if "head=" in path:
      ref = path.split("head=narupilot:", 1)[1]
      return [copy.deepcopy(r) for r in self.rows.values() if r["head"]["ref"] == ref]
    return copy.deepcopy(list(self.rows.values()))

  def api(self, path, method="GET", data=None, **kwargs):
    if method == "POST":
      self.writes.append((method, path))
      number = max(self.rows, default=0) + 1
      ref = data["head"]
      self.add(number, ref, git("rev-parse", "origin/"+ref), git("rev-parse", "origin/dev-source"),
               draft=data["draft"], body=data["body"], title=data["title"])
      return copy.deepcopy(self.rows[number])
    number = int(path.split("/")[1])
    if method == "PATCH":
      self.writes.append((method, path))
      self.rows[number].update(data)
    return copy.deepcopy(self.rows[number])

  def add(self, number, ref, head, base, **kwargs):
    repo = {"full_name": pipeline.REPO}
    self.rows[number] = dict(number=number, state="open", draft=False, comments=0, review_comments=0,
                             user={"login": "bot"}, head=dict(ref=ref, sha=head, repo=repo),
                             base=dict(ref="dev-source", sha=base, repo=repo), **{})
    self.rows[number].update(kwargs)

  def tip(self, branch):
    return git("rev-parse", "origin/"+branch)

  def ci(self, head, **kwargs):
    return "success", 123


def git(*args):
  return subprocess.check_output(["git", *args], stderr=subprocess.PIPE).decode().strip()


@unittest.skipUnless(__import__("shutil").which("git"), "git required")
class PipelineTest(unittest.TestCase):
  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.cwd = os.getcwd()
    self.env = patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                                      "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
                                      "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"})
    self.env.start()
    self.output = redirect_stdout(io.StringIO())
    self.output.__enter__()
    os.chdir(self.tmp.name)
    git("init", "-q")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.invalid")
    self.put("README.md", "upstream\n")
    self.put("opendbc/product", "old\n")
    self.put(".github/workflows/up.yml", "upstream workflow\n")
    git("add", ".")
    git("commit", "-qm", "upstream")
    self.old = git("rev-parse", "HEAD")
    self.ref("upstream", self.old)
    self.put("opendbc/product", "new\n")
    git("commit", "-qam", "new upstream")
    self.new = git("rev-parse", "HEAD")
    self.put("opendbc/product", "newer\n")
    git("commit", "-qam", "newer upstream")
    self.newer = git("rev-parse", "HEAD")
    git("checkout", "-q", "--detach", self.old)
    git("rm", "-q", ".github/workflows/up.yml")
    self.put(".github/workflows/ci.yml", "protected workflow\n")
    self.put(".github/inherited-disabled/up.yml", "upstream workflow\n")
    self.put("README.md", "local\n")
    self.put("docs/README.upstream.md", "upstream\n")
    self.put(stack.ROOT+"baselines.json", json.dumps({c: dict(base=self.old, parent_source=self.old)
                                                   for c in ("dev", "stable")}, indent=2)+"\n")
    self.put(stack.ROOT+"catalog.json", '{"schema_version": 1, "patches": []}\n')
    for c in ("dev", "stable"):
      self.put(stack.ROOT+c+".series", "")
    self.put("docs/patches/README.md", stack.index({}, {"dev": [], "stable": []}))
    git("add", ".")
    git("commit", "-qm", "protected")
    self.base = git("rev-parse", "HEAD")
    for name in ("dev-source", "main-source"):
      self.ref(name, self.base)
    self.api = FakeAPI()
    self.official = patch.object(pipeline, "official_ancestor", side_effect=lambda repo, a, b: stack.ancestor(a, b))
    self.official.start()

  def tearDown(self):
    self.official.stop()
    self.output.__exit__(None, None, None)
    self.env.stop()
    os.chdir(self.cwd)
    self.tmp.cleanup()

  def put(self, path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)

  def ref(self, name, sha):
    git("update-ref", "refs/remotes/origin/"+name, sha)

  def snapshot(self, pin=None, parent=None, base=None, mirror=None):
    return dict(dev_sha=base or self.base, opendbc_sha=pin or self.new, source_sha=parent or self.new,
                mirror_sha=mirror or self.old, pending=True, changed=False, changes={},
                safety_review_required=False)

  def register(self, plan, number=1, **kwargs):
    self.ref(plan["ref"], plan["head"])
    if plan["kind"] == "intake":
      self.ref("upstream", plan["snapshot"]["opendbc_sha"])
    self.api.add(number, plan["ref"], plan["head"], plan["base"], **kwargs)

  def test_intake_repeat_pin_parent_and_base_advance(self):
    snapshot = self.snapshot()
    first = pipeline.current_plan(self.api, "intake", snapshot)
    again = pipeline.current_plan(self.api, "intake", snapshot)
    self.assertEqual(first["head"], again["head"])
    self.register(first)
    snapshot["mirror_sha"] = self.new
    repeat = pipeline.current_plan(self.api, "intake", snapshot)
    self.assertEqual(repeat["head"], first["head"])
    self.assertEqual(repeat["prior"], first["head"])
    parent_only = pipeline.current_plan(self.api, "intake", self.snapshot(self.new, self.newer, mirror=self.new))
    self.assertTrue(stack.ancestor(first["head"], parent_only["head"]))
    self.register(parent_only)
    next_snapshot = self.snapshot(self.newer, self.newer, mirror=self.new)
    second = pipeline.current_plan(self.api, "intake", next_snapshot)
    self.assertEqual(second["ref"], first["ref"])
    self.assertTrue(stack.ancestor(parent_only["head"], second["head"]))
    self.register(second)
    # Same library pin, changed parent is still a new proposal.
    parent_change = self.snapshot(self.newer, self.base, mirror=self.newer)
    # Use a forward parent instead of a rewind.
    with self.assertRaisesRegex(ValueError, "rewind"):
      pipeline.current_plan(self.api, "intake", parent_change)
    moved = prep.commit(git("rev-parse", self.base+"^{tree}"), [self.base], "dev advanced")
    self.ref("dev-source", moved)
    # A conflicting PR can still report its original base after dev-source moves.
    moved_snapshot = self.snapshot(self.newer, self.newer, base=moved, mirror=self.newer)
    third = pipeline.current_plan(self.api, "intake", moved_snapshot)
    self.assertTrue(stack.ancestor(second["head"], third["head"]))
    self.assertEqual(third["ref"], first["ref"])
    pipeline.generated("intake", third["ref"], third["head"], moved)

  def test_stale_base_never_authorizes_ci_or_an_unrelated_parent(self):
    first = pipeline.current_plan(self.api, "intake", self.snapshot())
    self.register(first)
    row = self.api.rows[1]
    row["base"]["sha"] = self.new  # a different line of history, not a protected Dev base
    with self.assertRaisesRegex(ValueError, "stale PR checkout"):
      pipeline.current_plan(self.api, "intake", self.snapshot(mirror=self.new))
    row["base"]["sha"] = self.base
    moved = prep.commit(git("rev-parse", self.base+"^{tree}"), [self.base, self.new], "normal protected merge")
    self.ref("dev-source", moved)
    row["base"]["sha"] = self.new  # even a merged side parent cannot substitute for dev-source
    self.assertFalse(pipeline.managed_base(row, moved, first["head"]))
    row["base"]["sha"] = self.base
    updated = pipeline.current_plan(self.api, "intake", self.snapshot(base=moved, mirror=self.new))
    self.assertEqual(updated["pr"], 1)
    self.assertEqual(pipeline.parents(updated["head"])[0], moved)
    self.register(updated)
    self.api.rows[1].update(body=pipeline.body(first), title="old")
    self.api.rows[1]["base"]["sha"] = self.base
    # The API still records the old base after Git accepts the new head.
    pipeline.open_or_update(self.api, updated, "bot")
    self.assertIn(updated["head"], self.api.rows[1]["body"])
    self.assertEqual(self.api.rows[1]["base"]["sha"], self.base)
    with patch.object(self.api, "ci", side_effect=AssertionError("stale CI consumed")):
      blocked = pipeline.current_plan(self.api, "intake", self.snapshot(base=moved, mirror=self.new))
    self.assertEqual(blocked["state"], "stale CI base/head")
    self.assertFalse(pipeline.same_pr(self.api.rows[1], moved, updated["head"]))

  def test_user_commit_on_managed_branch_is_rejected(self):
    plan = pipeline.current_plan(self.api, "intake", self.snapshot())
    self.register(plan)
    tampered = prep.commit(git("rev-parse", plan["head"]+"^{tree}"), [plan["head"]], "user work")
    self.ref(plan["ref"], tampered)
    self.api.rows[1]["head"]["sha"] = tampered
    with self.assertRaisesRegex(ValueError, "parent|other work"):
      pipeline.current_plan(self.api, "intake", self.snapshot())

  def test_closed_proposal_does_not_reopen_or_duplicate(self):
    plan = pipeline.current_plan(self.api, "intake", self.snapshot())
    self.register(plan, state="closed")
    self.assertIsNone(pipeline.current_plan(self.api, "intake", self.snapshot(mirror=self.new)))
    self.assertEqual(self.api.writes, [])

  def test_no_pending_and_stale_mirror(self):
    snapshot = self.snapshot()
    snapshot["pending"] = False
    self.assertIsNone(pipeline.current_plan(self.api, "intake", snapshot))
    with self.assertRaisesRegex(ValueError, "stale mirror"):
      prep.prepare(self.snapshot(mirror=self.new))

  def install_releases(self):
    result = stack.replay(self.base, "dev")
    for channel, branch in (("dev", "dev"), ("stable", "main")):
      inputs = dict(channel=channel, source=self.base, base=self.old, parent_source=self.old,
                    patchset=result["patchset"], tree=result["tree"])
      commit = publish.make_commit(inputs, None)
      git("update-ref", "refs/tags/"+publish.release_tag(inputs), commit)
      self.ref(branch, commit)

  def test_channel_index_build_repeat_noop_and_closed(self):
    self.install_releases()
    plan = pipeline.current_plan(self.api, "index", None)
    self.assertIsNotNone(plan)
    self.register(plan)
    repeat = pipeline.current_plan(self.api, "index", None)
    self.assertEqual(repeat["head"], plan["head"])
    self.assertIn("채널별 패치", git("show", plan["head"]+":"+channel_index.INDEX))
    self.api.rows[1]["state"] = "closed"
    self.assertIsNone(pipeline.current_plan(self.api, "index", None))
    # Once merged, a generated index is a no-op.
    self.ref("dev-source", plan["head"])
    self.assertIsNone(pipeline.current_plan(self.api, "index", None))

  def test_update_preserves_manual_body_and_rejects_foreign_owner(self):
    plan = pipeline.current_plan(self.api, "intake", self.snapshot())
    self.register(plan, body=pipeline.body(plan)+"\nReviewer notes", title="old")
    pipeline.open_or_update(self.api, dict(plan, pr=1), "bot")
    self.assertTrue(self.api.rows[1]["body"].endswith("Reviewer notes"))
    with self.assertRaisesRegex(ValueError, "unrelated"):
      pipeline.open_or_update(self.api, dict(plan, pr=1), "someone-else")
    self.api.rows[1]["body"] = "human replacement"
    with self.assertRaisesRegex(ValueError, "manual edit"):
      pipeline.open_or_update(self.api, dict(plan, pr=1), "bot")

  def test_after_push_waits_for_both_pr_and_ref_without_repeating_writes(self):
    first = pipeline.current_plan(self.api, "intake", self.snapshot())
    self.register(first, body=pipeline.body(first), title="old")
    updated = pipeline.current_plan(self.api, "intake", self.snapshot(self.newer, self.newer, mirror=self.new))
    self.ref(updated["ref"], updated["head"])
    # One response still reports the old PR head; another has not yet advanced the Git ref.
    with patch("time.sleep") as pause, patch.object(self.api, "tip", wraps=self.api.tip) as tip:
      def advance(delay):
        if pause.call_count == 1:
          self.api.rows[1]["head"]["sha"] = updated["head"]
          tip.side_effect = lambda ref: first["head"] if ref == first["ref"] else self.base
        else:
          tip.side_effect = None
      pause.side_effect = advance
      pr = pipeline.open_or_update(self.api, updated, "bot")
      self.assertEqual(pause.call_count, 2)
      self.assertEqual(pr["head"]["sha"], updated["head"])
    self.assertEqual(self.api.writes, [("PATCH", "pulls/1")])
    self.assertIn(updated["head"], self.api.rows[1]["body"])

  def test_after_push_rejects_divergence_and_bounds_stale_reads(self):
    first = pipeline.current_plan(self.api, "intake", self.snapshot())
    self.register(first, body=pipeline.body(first), title="old")
    updated = pipeline.current_plan(self.api, "intake", self.snapshot(self.newer, self.newer, mirror=self.new))
    with patch("time.sleep") as pause, self.assertRaisesRegex(ValueError, "not visible"):
      pipeline.open_or_update(self.api, updated, "bot")
    self.assertEqual(pause.call_count, 3)
    for branch, wrong in ((first["ref"], self.newer), ("dev-source", self.new)):
      with self.subTest(branch=branch), patch("time.sleep") as pause:
        previous = self.api.tip(branch)
        self.ref(branch, wrong)
        with self.assertRaisesRegex(ValueError, "unrelated"):
          pipeline.open_or_update(self.api, updated, "bot")
        pause.assert_not_called()
        self.ref(branch, previous)
    self.api.rows[1]["head"]["sha"] = self.newer
    with patch("time.sleep") as pause, self.assertRaisesRegex(ValueError, "unrelated"):
      pipeline.open_or_update(self.api, updated, "bot")
    pause.assert_not_called()
    self.assertEqual(self.api.writes, [])

  def test_ambiguous_create_and_retirement_preserve_human_work(self):
    plan = pipeline.current_plan(self.api, "intake", self.snapshot())
    self.register(plan, draft=True, body="human notes")
    plan = dict(plan, superseded=[1], pr=1)
    pipeline.retire(self.api, plan, self.api.rows[1], "bot")
    self.assertEqual(self.api.rows[1]["state"], "open")
    self.assertEqual(self.api.writes, [])

  def test_ambiguous_create_reconciles_existing_pr(self):
    plan = pipeline.current_plan(self.api, "intake", self.snapshot())
    self.ref(plan["ref"], plan["head"])
    original = self.api.api

    def timeout_after_create(path, method="GET", data=None, **kwargs):
      result = original(path, method, data, **kwargs)
      if method == "POST":
        raise pipeline.APIError(0, path)
      return result

    with patch.object(self.api, "api", side_effect=timeout_after_create), patch("time.sleep") as pause, \
         patch.object(self.api, "tip", side_effect=[self.base, pipeline.APIError(404, "ref"), self.base, plan["head"]]):
      pr = pipeline.open_or_update(self.api, plan, "bot")
    pause.assert_called_once_with(2)
    self.assertEqual(pr["number"], 1)
    self.assertEqual(self.api.writes, [("POST", "pulls")])

  def test_retire_only_untouched_legacy_duplicate(self):
    first = pipeline.current_plan(self.api, "intake", self.snapshot())
    self.register(first, body=f"Parent {self.new}. Review vehicle, firmware, safety and control changes before merge. "
                              "Evidence https://github.com/narupilot/opendbc/actions/runs/123", draft=True)
    info = dict(base=self.newer, parent_source=self.newer)
    moved = prep.commit(git("rev-parse", self.base+"^{tree}"), [self.base], "protected source advanced")
    self.ref("dev-source", moved)
    head = prep.candidate(moved, info)
    second = dict(kind="intake", ref=pipeline.PREFIX["intake"]+head, head=head, base=moved,
                  snapshot=self.snapshot(self.newer, self.newer, mirror=self.new))
    self.register(second, number=2, draft=True, body=pipeline.MANAGED+"intake -->\n<!-- /managed -->")
    plan = pipeline.current_plan(self.api, "intake", self.snapshot(self.newer, self.newer, base=moved, mirror=self.newer))
    self.assertEqual(plan["superseded"], [1])
    self.api.rows[2]["base"]["sha"] = self.base  # Opening snapshot retained by GitHub.
    self.api.rows[1]["comments"] = 1
    pipeline.retire(self.api, plan, self.api.rows[2], "bot")
    self.assertEqual(self.api.rows[1]["state"], "open")
    self.api.rows[1]["comments"] = 0
    pipeline.retire(self.api, plan, self.api.rows[2], "bot")
    self.assertEqual(self.api.rows[1]["state"], "closed")
    self.assertIn("후속 후보 #2", self.api.rows[1]["body"])


if __name__ == "__main__":
  unittest.main()
