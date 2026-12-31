import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
  "publish", Path(__file__).resolve().parents[2] / "scripts/narupilot/publish.py")
publish = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publish)


class FakeGitHub:
  def __init__(self):
    self.record = None
    self.assets = {}
    self.created = 0
    self.published = 0

  def release(self, tag):
    return self.record

  def create(self, tag, directory, dev):
    self.created += 1
    self.record = {"draft": True, "prerelease": dev,
                    "assets": [{"name": n} for n in publish.ASSETS]}
    self.assets = {p.name: p.read_bytes() for p in directory.iterdir()}

  def download_asset(self, asset):
    return self.assets[asset["name"]]

  def upload(self, tag, paths):
    for path in paths:
      self.assets[path.name] = path.read_bytes()
      self.record["assets"].append({"name": path.name})

  def publish(self, tag):
    self.published += 1
    self.record["draft"] = False


@unittest.skipUnless(shutil.which("git"), "git required")
class PublisherTest(unittest.TestCase):
  def setUp(self):
    self.temp = tempfile.TemporaryDirectory()
    self.cwd = os.getcwd()
    root = Path(self.temp.name)
    self.remote = root / "remote.git"
    self.work = root / "work"
    self.work.mkdir()
    subprocess.run(["git", "init", "--bare", str(self.remote)], check=True, capture_output=True)
    os.chdir(self.work)
    self.git("init")
    self.git("config", "user.name", "Test")
    self.git("config", "user.email", "test@example.invalid")
    self.git("remote", "add", "origin", str(self.remote))
    Path("product").write_text("verified\n")
    self.git("add", "product")
    self.git("commit", "-m", "source")
    self.source = self.git("rev-parse", "HEAD")
    self.tree = self.git("rev-parse", "HEAD^{tree}")
    self.git("push", "origin", "HEAD:refs/heads/dev-source")
    self.inputs = dict(channel="dev", source=self.source, tree=self.tree,
                       base="a"*40, parent_source="b"*40, patchset="c"*64)
    self.gh = FakeGitHub()
    real_git = publish.git

    def fixture_git(*args, **kwargs):
      if args == ("remote", "get-url", "--push", "origin"):
        return "https://github.com/narupilot/opendbc.git"
      return real_git(*args, **kwargs)

    self.patches = [patch.object(publish, "git", side_effect=fixture_git),
                    patch.dict(os.environ, {"GH_TOKEN": "fixture"})]
    for p in self.patches:
      p.start()

  def tearDown(self):
    for p in reversed(self.patches):
      p.stop()
    os.chdir(self.cwd)
    self.temp.cleanup()

  def git(self, *args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()

  def test_parent_hold_before_first_tag(self):
    def held():
      raise RuntimeError("parent hold")
    with self.assertRaisesRegex(RuntimeError, "parent hold"):
      publish.execute(self.inputs, self.gh, authorize=held)
    self.assertEqual(self.git("ls-remote", "origin", "refs/tags/*"), "")
    self.assertEqual(self.gh.created, 0)

  def test_source_race_during_final_gate(self):
    calls = []
    def moved():
      calls.append(True)
      if len(calls) == 3:
        self.git("commit", "--allow-empty", "-m", "newer source")
        self.git("push", "origin", "HEAD:refs/heads/dev-source")
    with self.assertRaisesRegex(RuntimeError, "Remote changed"):
      publish.execute(self.inputs, self.gh, authorize=moved)
    self.assertEqual(self.git("ls-remote", "origin", "refs/heads/dev"), "")

  def test_publish_and_retry(self):
    tag = publish.execute(self.inputs, self.gh)
    commit = self.git("ls-remote", "origin", "refs/heads/dev").split()[0]
    self.assertEqual(self.git("rev-parse", commit + "^{tree}"), self.tree)
    self.assertEqual(self.git("show", "-s", "--format=%P", commit), self.source)
    self.assertEqual(publish.execute(self.inputs, self.gh), tag)
    self.assertEqual((self.gh.created, self.gh.published), (1, 1))

  def test_draft_recovery(self):
    with patch.object(self.gh, "publish", side_effect=RuntimeError("network")):
      with self.assertRaisesRegex(RuntimeError, "network"):
        publish.execute(self.inputs, self.gh)
    self.assertTrue(self.gh.record["draft"])
    publish.execute(self.inputs, self.gh)
    self.assertEqual((self.gh.created, self.gh.published), (1, 1))

  def test_corrupt_download_never_published(self):
    with patch.object(self.gh, "publish", side_effect=RuntimeError("network")):
      with self.assertRaises(RuntimeError):
        publish.execute(self.inputs, self.gh)
    self.gh.assets["source.tar.gz"] = b"corrupt"
    with self.assertRaisesRegex(RuntimeError, "integrity"):
      publish.execute(self.inputs, self.gh)
    self.assertEqual(self.gh.published, 0)

  def test_partial_draft_recovery_before_deployment(self):
    with patch.object(self.gh, "download_asset", side_effect=RuntimeError("download")):
      with self.assertRaisesRegex(RuntimeError, "download"):
        publish.execute(self.inputs, self.gh)
    self.assertEqual(self.git("ls-remote", "origin", "refs/heads/dev"), "")
    self.gh.record["assets"] = self.gh.record["assets"][:1]
    publish.execute(self.inputs, self.gh)
    self.assertEqual((self.gh.created, self.gh.published), (1, 1))

  def test_documentation_only_source_reuses_release(self):
    tag = publish.execute(self.inputs, self.gh)
    self.git("commit", "--allow-empty", "-m", "source documentation")
    self.inputs["source"] = self.git("rev-parse", "HEAD")
    self.git("push", "origin", "HEAD:refs/heads/dev-source")
    self.assertEqual(publish.execute(self.inputs, self.gh), tag)
    self.assertEqual((self.gh.created, self.gh.published), (1, 1))

  def test_verify_existing_is_read_only_and_accepts_descendant(self):
    tag = publish.execute(self.inputs, self.gh)
    self.git("commit", "--allow-empty", "-m", "documentation")
    self.inputs["source"] = self.git("rev-parse", "HEAD")
    clone = Path(self.temp.name) / "reader"
    subprocess.run(["git", "clone", "--no-local", "--single-branch", "--branch", "dev-source",
                    str(self.remote), str(clone)], check=True, capture_output=True)
    # Include the descendant source without fetching the deployment commit.
    self.git("push", "origin", "HEAD:refs/heads/dev-source")
    subprocess.run(["git", "fetch", "origin", self.source], cwd=clone, check=True, capture_output=True)
    subprocess.run(["git", "fetch", str(self.work), self.inputs["source"]], cwd=clone,
                   check=True, capture_output=True)
    os.chdir(clone)
    try:
      refs = self.git("show-ref")
      fetch_head = Path(".git/FETCH_HEAD").read_bytes()
      with patch.object(publish, "make_commit", side_effect=AssertionError("commit write")):
        self.assertEqual(publish.verify_existing(self.inputs, self.gh), tag)
      self.assertEqual(self.git("show-ref"), refs)
      self.assertEqual(Path(".git/FETCH_HEAD").read_bytes(), fetch_head)
      self.assertEqual((self.gh.created, self.gh.published), (1, 1))
    finally:
      os.chdir(self.work)

  def test_verify_existing_missing_changed_and_corrupt(self):
    self.assertIsNone(publish.verify_existing(self.inputs, self.gh))
    tag = publish.execute(self.inputs, self.gh)
    self.assertEqual(publish.verify_existing(self.inputs, self.gh), tag)
    self.assertIsNone(publish.verify_existing(dict(self.inputs, parent_source="d" * 40), self.gh))
    self.gh.record["draft"] = True
    self.assertIsNone(publish.verify_existing(self.inputs, self.gh))
    self.gh.record["assets"] = self.gh.record["assets"][:1]
    self.assertIsNone(publish.verify_existing(self.inputs, self.gh))
    name = self.gh.record["assets"][0]["name"]
    original = self.gh.assets[name]
    self.gh.assets[name] = b"corrupt"
    with self.assertRaisesRegex(RuntimeError, "integrity"):
      publish.verify_existing(self.inputs, self.gh)
    self.gh.assets[name] = original
    self.gh.record["assets"] = [{"name": n} for n in publish.ASSETS]
    self.gh.record["draft"] = False
    self.gh.assets["release.json"] = b"corrupt"
    with self.assertRaisesRegex(RuntimeError, "integrity"):
      publish.verify_existing(self.inputs, self.gh)
    self.assertEqual((self.gh.created, self.gh.published), (1, 1))

  def test_source_changed(self):
    self.inputs["source"] = "d"*40
    with self.assertRaisesRegex(RuntimeError, "Source branch changed"):
      publish.execute(self.inputs, self.gh)
    self.assertIsNone(self.gh.record)

  def test_workflows_rejected(self):
    Path(".github/workflows").mkdir(parents=True)
    Path(".github/workflows/test.yml").write_text("test")
    self.git("add", ".github")
    tree = self.git("write-tree")
    self.inputs["tree"] = tree
    with self.assertRaisesRegex(RuntimeError, "workflows"):
      publish.execute(self.inputs, self.gh)

  def test_next_commit_preserves_previous_parent(self):
    publish.execute(self.inputs, self.gh)
    old = self.git("ls-remote", "origin", "refs/heads/dev").split()[0]
    Path("product").write_text("next\n")
    self.git("add", "product")
    self.git("commit", "-m", "next source")
    self.inputs.update(source=self.git("rev-parse", "HEAD"), tree=self.git("rev-parse", "HEAD^{tree}"))
    self.git("push", "origin", "HEAD:refs/heads/dev-source")
    self.gh = FakeGitHub()
    publish.execute(self.inputs, self.gh)
    new = self.git("ls-remote", "origin", "refs/heads/dev").split()[0]
    self.assertEqual(self.git("show", "-s", "--format=%P", new).split(), [old, self.inputs["source"]])

  def test_same_tree_different_parent_requires_new_release(self):
    first = publish.execute(self.inputs, self.gh)
    old = self.git("ls-remote", "origin", "refs/heads/dev").split()[0]
    self.inputs["parent_source"] = "d" * 40
    self.gh = FakeGitHub()
    second = publish.execute(self.inputs, self.gh)
    new = self.git("ls-remote", "origin", "refs/heads/dev").split()[0]
    self.assertNotEqual(first, second)
    self.assertEqual(self.git("show", "-s", "--format=%P", new).split(), [old, self.source])
    self.assertEqual(publish.execute(self.inputs, self.gh), second)
    self.assertEqual((self.gh.created, self.gh.published), (1, 1))

  def test_published_before_deployment_failure_is_reused(self):
    real_git = publish.git

    def fail_deploy(*args, **kwargs):
      if args[0] == "push" and args[-1].endswith(":refs/heads/dev"):
        raise RuntimeError("deployment unavailable")
      return real_git(*args, **kwargs)

    with patch.object(publish, "git", side_effect=fail_deploy):
      with self.assertRaisesRegex(RuntimeError, "deployment unavailable"):
        publish.execute(self.inputs, self.gh)
    self.assertFalse(self.gh.record["draft"])
    self.assertEqual(self.git("ls-remote", "origin", "refs/heads/dev"), "")
    publish.execute(self.inputs, self.gh)
    self.assertEqual((self.gh.created, self.gh.published), (1, 1))
    self.assertTrue(self.git("ls-remote", "origin", "refs/heads/dev"))

  def test_channels_have_independent_deployment_history(self):
    dev_tag = publish.execute(self.inputs, self.gh)
    dev = self.git("ls-remote", "origin", "refs/heads/dev").split()[0]
    self.git("push", "origin", "HEAD:refs/heads/main-source")
    stable_inputs = dict(self.inputs, channel="stable")
    stable_gh = FakeGitHub()
    stable_tag = publish.execute(stable_inputs, stable_gh)
    stable = self.git("ls-remote", "origin", "refs/heads/main").split()[0]
    self.assertNotEqual(dev_tag, stable_tag)
    self.assertEqual(self.git("show", "-s", "--format=%P", stable), self.source)
    self.assertEqual(self.git("ls-remote", "origin", "refs/heads/dev").split()[0], dev)
    self.assertFalse(stable_gh.record["prerelease"])
    self.assertEqual(publish.execute(stable_inputs, stable_gh), stable_tag)

  def test_historical_tag_cannot_replace_newer_deployment(self):
    original = self.inputs.copy()
    publish.execute(self.inputs, self.gh)
    Path("product").write_text("next\n")
    self.git("add", "product")
    self.git("commit", "-m", "next")
    self.inputs.update(source=self.git("rev-parse", "HEAD"), tree=self.git("rev-parse", "HEAD^{tree}"))
    self.git("push", "origin", "HEAD:refs/heads/dev-source")
    self.gh = FakeGitHub()
    publish.execute(self.inputs, self.gh)
    deployed = self.git("ls-remote", "origin", "refs/heads/dev")
    self.git("push", "--force", "origin", original["source"] + ":refs/heads/dev-source")
    with self.assertRaisesRegex(RuntimeError, "outside deployment history"):
      publish.execute(original, self.gh)
    self.assertEqual(self.git("ls-remote", "origin", "refs/heads/dev"), deployed)


if __name__ == "__main__":
  unittest.main()


class VisibilityTest(unittest.TestCase):
  def test_delayed_listing_does_not_duplicate_draft(self):
    gh = FakeGitHub()
    inputs = {"channel": "dev"}
    with patch.object(publish, "artifacts", return_value={n:b"ok" for n in publish.ASSETS}), \
         patch.object(publish.time, "sleep") as sleep:
      original = gh.release
      calls = iter([None, None, None])
      gh.release = lambda tag: next(calls, original(tag))
      self.assertTrue(publish.complete_draft(gh, inputs, "a"*40)["draft"])
      self.assertEqual((gh.created, sleep.call_count), (1,2))
      with self.assertRaisesRegex(RuntimeError, "not visible"):
        publish.verify_release(gh, inputs, "a"*40, published=True)
      self.assertEqual(gh.created, 1)
