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
