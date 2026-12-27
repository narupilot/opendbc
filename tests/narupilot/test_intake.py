"""Offline tests for the read-only opendbc intake."""
import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("intake", ROOT / "scripts/narupilot/intake.py")
intake = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intake)

with patch.object(sys, "path", [str(ROOT / "scripts/narupilot"), *sys.path]):
  import prepare_update as update


A, B, C = (c * 40 for c in "abc")


class IntakeTests(unittest.TestCase):
  def test_ancestor_checks_merge_base_not_just_status(self):
    for response, expected in [
      ({"status": "ahead", "merge_base_commit": {"sha": A}}, True),
      ({"status": "ahead", "merge_base_commit": {"sha": C}}, False),
      ({"status": "diverged", "merge_base_commit": {"sha": C}}, False),
    ]:
      with self.subTest(response=response), patch.object(intake, "api", return_value=response):
        self.assertEqual(intake.ancestor(intake.DBC, A, B), expected)
    with self.assertRaises(intake.IntakeError):
      intake.ancestor(intake.DBC, "bad", B)

  def test_pin_requires_gitlink(self):
    for tree in [
      {"tree": [{"path": "opendbc_repo", "mode": "100644", "type": "blob", "sha": A}]},
      {"truncated": True, "tree": [{"path": "opendbc_repo", "mode": "160000", "type": "commit", "sha": A}]},
      {"tree": []},
    ]:
      with self.subTest(tree=tree), patch.object(intake, "api", return_value=tree):
        with self.assertRaises(intake.IntakeError):
          intake.pin_at(B)
    with patch.object(intake, "api", return_value={
      "tree": [{"path": "opendbc_repo", "mode": "160000", "type": "commit", "sha": A}]
    }):
      self.assertEqual(intake.pin_at(B), A)

  def test_discovery_and_classification(self):
    def api(path):
      self.assertIn(f"compare/{A}...{B}", path)
      return {"files": [{"filename": "opendbc/safety/test.c"}, {"filename": "README.md"}]}
    with patch.object(intake, "accepted_parent", return_value=C), \
         patch.object(intake, "remote_tip", return_value=B), \
         patch.object(intake, "ancestor", return_value=True), \
         patch.object(intake, "pin_at", return_value=B), \
         patch.object(intake, "run", return_value=A), patch.object(intake, "api", side_effect=api):
      result = intake.discover(Path("."))
    self.assertEqual((result["source_sha"], result["opendbc_sha"], result["changed"]), (C, B, True))
    self.assertTrue(result["safety_review_required"])
    self.assertEqual(result["changes"]["safety"], ["opendbc/safety/test.c"])
    self.assertEqual(result["changes"]["other"], ["README.md"])

  def test_discovery_blocks_divergence_and_incomplete_diff(self):
    with patch.object(intake, "accepted_parent", return_value=C), \
         patch.object(intake, "remote_tip", return_value=B), \
         patch.object(intake, "pin_at", return_value=B), \
         patch.object(intake, "run", return_value=A), \
         patch.object(intake, "ancestor", side_effect=[True, True, False]):
      with self.assertRaisesRegex(intake.IntakeError, "rewind or diverge"):
        intake.discover(Path("."))
    with patch.object(intake, "accepted_parent", return_value=C), \
         patch.object(intake, "remote_tip", return_value=B), \
         patch.object(intake, "pin_at", return_value=B), \
         patch.object(intake, "run", return_value=A), \
         patch.object(intake, "ancestor", return_value=True), \
         patch.object(intake, "api", return_value={"files": [{}] * 300}):
      with self.assertRaisesRegex(intake.IntakeError, "complete"):
        intake.discover(Path("."))

  def test_unchanged_pin(self):
    with patch.object(intake, "accepted_parent", return_value=C), \
         patch.object(intake, "remote_tip", return_value=B), \
         patch.object(intake, "pin_at", return_value=A), \
         patch.object(intake, "run", return_value=A), \
         patch.object(intake, "ancestor", return_value=True), patch.object(intake, "api") as api:
      result = intake.discover(Path("."))
    self.assertFalse(result["changed"])
    self.assertEqual(result["changes"], {"safety": [], "other": []})
    api.assert_not_called()

  def test_missing_remote_tags_blocks(self):
    with patch.object(intake, "run", side_effect=['[[{"ref":"refs/tags/narupilot/staging-ledger/x","object":{"type":"tag","sha":"' + A + '"}}]]', ""]):
      with self.assertRaisesRegex(intake.IntakeError, "missing or changed"):
        intake.accepted_parent(Path("."))

  def test_renamed_safety_file_is_sensitive(self):
    result = intake.classify([{"filename": "new.c", "previous_filename": "safety/old.c"}])
    self.assertEqual(result["safety"], ["new.c"])


class WorkflowInventoryTest(unittest.TestCase):
  def test_exact_review_rebuilds_archive_only_and_fails_closed_on_tampering(self):
    with tempfile.TemporaryDirectory() as directory:
      previous = os.getcwd()
      os.chdir(directory)
      def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()
      def commit():
        git("add", "-A")
        git("-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "-qm", "sample")
        return git("rev-parse", "HEAD")
      try:
        git("init", "-q")
        live = Path(".github/workflows")
        archive = Path(".github/inherited-disabled")
        live.mkdir(parents=True)
        (live / "old.yml").write_text("old")
        mirror = commit()
        git("update-ref", "refs/remotes/origin/upstream", mirror)
        live.rename(archive)
        live.mkdir()
        (live / "ci.yml").write_text("trusted")
        old = commit()
        git("update-ref", "refs/remotes/origin/dev-source", old)
        (live / "ci.yml").unlink()
        (live / "new.yml").write_text("reviewed")
        pin = commit()
        snapshot = {"mirror_sha": mirror, "opendbc_sha": pin}
        with self.assertRaisesRegex(ValueError, "unreviewed"):
          update.check_workflows(snapshot)
        transition = tuple(git("rev-parse", ref+":.github/workflows") for ref in (mirror, pin))
        with patch.object(update, "REVIEWED_WORKFLOW_CHANGES", {transition}):
          rows = update.operations(update.files(old), update.files(pin))
          tree = update.tree(rows)
          update.check_workflows(snapshot, tree)
          self.assertNotIn(".github/inherited-disabled/old.yml", rows)
          self.assertEqual(git("show", tree+":.github/inherited-disabled/new.yml"), "reviewed")
          self.assertEqual(git("show", tree+":.github/workflows/ci.yml"), "trusted")
          with self.assertRaisesRegex(ValueError, "wrong disabled"):
            update.check_workflows(snapshot, old)
          rows[".github/workflows/new.yml"] = rows[".github/inherited-disabled/new.yml"]
          with self.assertRaisesRegex(ValueError, "active workflows"):
            update.check_workflows(snapshot, update.tree(rows))
          with self.assertRaisesRegex(ValueError, "unreviewed"):
            update.check_workflows(dict(snapshot, opendbc_sha=old))
        update.check_workflows(dict(snapshot, opendbc_sha=mirror), old)
      finally:
        os.chdir(previous)

  def test_inherited_symlink_is_rejected(self):
    with self.assertRaisesRegex(ValueError, "invalid inherited"):
      update.operations({}, {".github/workflows/ci.yml": b"120000 blob "+A.encode()})


if __name__ == "__main__":
  unittest.main()
