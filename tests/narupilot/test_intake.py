"""Offline tests for the read-only opendbc intake."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("intake", ROOT / "scripts/narupilot/intake.py")
intake = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intake)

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


if __name__ == "__main__":
  unittest.main()
