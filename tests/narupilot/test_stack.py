import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts.narupilot.patch_stack import ROOT, catalog, index, replay, selected, validate_changes


class StackTest(unittest.TestCase):
  def test_dependencies_and_approval(self):
    rows = {key: {"depends_on": deps, "approval": {"status": status}} for key, deps, status in [
      ("a@1", [], "approved"), ("a@2", [], "experimental"), ("b@1", ["a@1"], "approved")]}
    self.assertEqual(selected(rows, "a@1\nb@1", "stable"), ["a@1", "b@1"])
    self.assertEqual(selected(rows, "a@2", "dev"), ["a@2"])
    for sequence in ["b@1", "a@1\na@2", "a@2", "b@1\na@1", "missing"]:
      with self.assertRaises(ValueError):
        selected(rows, sequence, "stable")


class CatalogTest(unittest.TestCase):
  def git(self, *args, data=None):
    return subprocess.check_output(["git", *args], input=data, stderr=subprocess.PIPE).decode().strip()

  def write(self, path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode())

  def commit(self):
    self.git("add", "-A")
    self.git("commit", "-qm", "fixture")
    return self.git("rev-parse", "HEAD")

  def setUp(self):
    self.cwd = os.getcwd()
    self.tmp = tempfile.TemporaryDirectory()
    os.chdir(self.tmp.name)
    self.addCleanup(self.tmp.cleanup)
    self.addCleanup(os.chdir, self.cwd)
    self.git("init", "-q")
    self.git("config", "user.name", "Test")
    self.git("config", "user.email", "test@localhost")
    self.git("commit", "-q", "--allow-empty", "-m", "base")
    self.base = self.git("rev-parse", "HEAD")
    self.config = {c: {"base": self.base, "parent_source": "a"*40} for c in ("dev", "stable")}
    self.records = {"schema_version": 1, "patches": []}
    for name in ("a", "b"):
      source = ("1" if name == "a" else "2")*40
      patch = f"From {source} Mon Sep 17 00:00:00 2001\n{name}\n".encode()
      file = f"versions/{name}/1.0.0.patch"
      self.write(ROOT+file, patch)
      row = {"version": "1.0.0", "file": file, "source_commit": source,
             "sha256": hashlib.sha256(patch).hexdigest(), "depends_on": ["a@1.0.0"] if name == "b" else [],
             "approval": {"status": "experimental"}}
      self.records["patches"].append({"id": name, "versions": [row]})
    self.save()
    self.write(ROOT+"dev.series", "a@1.0.0\nb@1.0.0\n")
    self.write(ROOT+"stable.series", "")
    self.old = self.commit()

  def save(self):
    self.write(ROOT+"catalog.json", json.dumps(self.records))
    self.write(ROOT+"baselines.json", json.dumps(self.config))

  def test_immutable_catalog_and_other_channel(self):
    self.records["patches"].reverse()
    self.save()
    new = self.commit()
    with self.assertRaisesRegex(ValueError, "catalog order"):
      validate_changes(self.old, new, "dev", self.old)
    self.git("reset", "--hard", self.old)
    self.records["patches"].reverse()
    self.records["patches"][0]["versions"][0]["approval"]["status"] = "approved"
    self.save()
    new = self.commit()
    with self.assertRaisesRegex(ValueError, "immutable"):
      validate_changes(self.old, new, "dev", self.old)
    self.git("reset", "--hard", self.old)
    self.records["patches"][0]["versions"][0]["approval"]["status"] = "experimental"
    self.write(ROOT+"stable.series", "a@1.0.0\n")
    new = self.commit()
    with self.assertRaisesRegex(ValueError, "other channel series"):
      validate_changes(self.old, new, "dev", self.old)

  def test_unlisted_files_and_symlinks(self):
    self.write(ROOT+".hidden", "hidden")
    new = self.commit()
    with self.assertRaisesRegex(ValueError, "catalog file"):
      catalog(new)
    self.git("reset", "--hard", self.old)
    path = Path(ROOT+"versions/a/1.0.0.patch")
    contents = path.read_bytes()
    path.unlink()
    self.write("elsewhere", contents)
    path.symlink_to("../../../../elsewhere")
    new = self.commit()
    with self.assertRaisesRegex(ValueError, "catalog file mode"):
      catalog(new)

  def test_baseline_must_advance(self):
    orphan = self.git("commit-tree", self.git("rev-parse", self.old+"^{tree}"), "-m", "unrelated")
    self.config["dev"]["base"] = orphan
    self.save()
    new = self.commit()
    with self.assertRaisesRegex(ValueError, "baseline must advance"):
      validate_changes(self.old, new, "dev", self.old)
    self.git("reset", "--hard", self.old)
    self.config["dev"]["base"] = self.old
    self.save()
    new = self.commit()
    validate_changes(self.old, new, "dev", self.old)

  def test_stable_promotion_matches_dev_dependencies_and_bytes(self):
    for item in self.records["patches"]:
      item["versions"][0]["approval"]["status"] = "approved"
    self.save()
    self.write(ROOT+"stable.series", "a@1.0.0\nb@1.0.0\n")
    new = self.commit()
    validate_changes(self.old, new, "stable", self.old)
    self.git("reset", "--hard", self.old)
    self.records["patches"][1]["versions"][0]["depends_on"] = []
    self.save()
    different_dev = self.commit()
    with self.assertRaisesRegex(ValueError, "different from Dev"):
      validate_changes(self.old, new, "stable", different_dev)

  def test_stable_needs_actual_dev_selection_and_cannot_stockpile_approvals(self):
    for item in self.records["patches"]:
      item["versions"][0]["approval"]["status"] = "approved"
    self.save()
    self.write(ROOT+"stable.series", "a@1.0.0\nb@1.0.0\n")
    proposed = self.commit()
    self.write(ROOT+"stable.series", "a@1.0.0\n")
    inactive = self.commit()
    self.git("checkout", "-q", "--detach", self.old)
    self.write(ROOT+"dev.series", "a@1.0.0\n")
    catalog_only = self.commit()
    with self.assertRaisesRegex(ValueError, "not selected by verified Dev"):
      validate_changes(self.old, proposed, "stable", catalog_only)
    with self.assertRaisesRegex(ValueError, "unselected approval"):
      validate_changes(self.old, inactive, "stable", self.old)

  def test_stable_respects_dev_order_and_keeps_operations_separate(self):
    self.records["patches"][1]["versions"][0]["depends_on"] = []
    self.save()
    dev = self.commit()
    for item in self.records["patches"]:
      item["versions"][0]["approval"]["status"] = "approved"
    self.save()
    self.write(ROOT+"stable.series", "a@1.0.0\nb@1.0.0\n")
    approved = self.commit()
    self.assertEqual(validate_changes(dev, approved, "stable", dev), ["a@1.0.0","b@1.0.0"])
    self.write(ROOT+"stable.series", "b@1.0.0\na@1.0.0\n")
    changed = self.commit()
    with self.assertRaisesRegex(ValueError, "Stable patch order"):
      validate_changes(approved, changed, "stable", dev)
    self.git("checkout", "-q", "--detach", approved)
    self.write("scripts/narupilot/check.py", "pass\n")
    mixed = self.commit()
    with self.assertRaisesRegex(ValueError, "mixed Stable and operations"):
      validate_changes(dev, mixed, "stable", dev)

  def test_bad_dependencies_and_duplicate_json(self):
    self.records["patches"][0]["versions"][0]["depends_on"] = ["missing@1.0.0"]
    self.save()
    new = self.commit()
    with self.assertRaisesRegex(ValueError, "invalid dependencies"):
      catalog(new)
    self.git("reset", "--hard", self.old)
    self.write(ROOT+"catalog.json", '{"schema_version":1,"schema_version":1,"patches":[]}')
    new = self.commit()
    with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
      catalog(new)

  def test_replay_rejects_multiple_messages_in_one_patch(self):
    self.git("checkout", "--detach", self.base)
    self.write("opendbc/one", "one")
    first = self.commit()
    self.write("opendbc/two", "two")
    second = self.commit()
    patch = subprocess.check_output(["git", "format-patch", "--stdout", "--no-signature", self.base+".."+second])
    self.git("checkout", "--detach", self.old)
    row = self.records["patches"][0]["versions"][0]
    row.update(source_commit=first, sha256=hashlib.sha256(patch).hexdigest())
    self.write(ROOT+row["file"], patch)
    self.save()
    self.write(ROOT+"dev.series", "a@1.0.0\n")
    source = self.commit()
    rows = catalog(source)
    self.write("docs/patches/README.md", index(rows, {"dev": ["a@1.0.0"], "stable": []}))
    source = self.commit()
    with self.assertRaisesRegex(ValueError, "patch must contain one commit"):
      replay(source, "dev", verify=False)

  def test_replay_rejects_rename_from_outside_product(self):
    self.git("checkout", "--detach", self.base)
    self.write("outside", "content")
    base = self.commit()
    Path("opendbc").mkdir()
    self.git("mv", "outside", "opendbc/inside")
    product = self.commit()
    patch = subprocess.check_output(["git", "format-patch", "-1", "--stdout", "--no-signature", product])
    self.git("checkout", "--detach", self.old)
    row = self.records["patches"][0]["versions"][0]
    row.update(source_commit=product, sha256=hashlib.sha256(patch).hexdigest())
    self.config["dev"]["base"] = base
    self.write(ROOT+row["file"], patch)
    self.save()
    self.write(ROOT+"dev.series", "a@1.0.0\n")
    source = self.commit()
    self.write("docs/patches/README.md", index(catalog(source), {"dev": ["a@1.0.0"], "stable": []}))
    source = self.commit()
    with self.assertRaisesRegex(ValueError, "invalid product paths"):
      replay(source, "dev", verify=False)
