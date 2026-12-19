import unittest
from scripts.narupilot.patch_stack import selected


class StackTest(unittest.TestCase):
  def test_dependencies_and_approval(self):
    rows = {key: {"depends_on": deps, "approval": {"status": status}} for key, deps, status in [
      ("a@1", [], "approved"), ("a@2", [], "experimental"), ("b@1", ["a@1"], "approved")]}
    self.assertEqual(selected(rows, "a@1\nb@1", "stable"), ["a@1", "b@1"])
    self.assertEqual(selected(rows, "a@2", "dev"), ["a@2"])
    for sequence in ["b@1", "a@1\na@2", "a@2", "b@1\na@1", "missing"]:
      with self.assertRaises(ValueError):
        selected(rows, sequence, "stable")
