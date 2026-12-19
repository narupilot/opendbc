#!/usr/bin/env python3
"""Read-only opendbc pin discovery from the accepted narupilot source.

The parent checkout must be a trusted workflow checkout with all staging
ledger tags fetched. No Git refs, files, or remote resources are modified.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys

SHA = re.compile(r"[0-9a-f]{40}")
PARENT = "narupilot/narupilot"
SOURCE = "sunnypilot/sunnypilot"
DBC = "sunnypilot/opendbc"
PREFIX = "refs/tags/narupilot/staging-ledger/"


class IntakeError(RuntimeError):
  pass


def run(*args, cwd=None):
  result = subprocess.run(args, cwd=cwd, text=True, capture_output=True)
  if result.returncode:
    raise IntakeError(f"{args[0]} failed: {result.stderr.strip() or result.returncode}")
  return result.stdout.strip()


def api(path):
  try:
    return json.loads(run("gh", "api", path))
  except (ValueError, TypeError) as exc:
    raise IntakeError(f"invalid GitHub response for {path}") from exc


def sha(value):
  if not isinstance(value, str) or not SHA.fullmatch(value):
    raise IntakeError("expected a full lowercase commit SHA")
  return value


def remote_tip(repo, branch):
  obj = api(f"repos/{repo}/git/ref/heads/{branch}").get("object", {})
  if obj.get("type") != "commit":
    raise IntakeError(f"{repo}/{branch} is not a commit")
  return sha(obj.get("sha"))


def ancestor(repo, older, newer):
  sha(older)
  sha(newer)
  if older == newer:
    return True
  data = api(f"repos/{repo}/compare/{older}...{newer}")
  return data.get("status") in {"ahead", "identical"} and data.get("merge_base_commit", {}).get("sha") == older


def load_parent_ledger(parent):
  path = parent / "scripts/narupilot/staging_ledger.py"
  spec = importlib.util.spec_from_file_location("parent_staging_ledger", path)
  if spec is None or spec.loader is None:
    raise IntakeError("cannot load trusted parent staging ledger validator")
  module = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(module)
  return module


def accepted_parent(parent):
  # Compare annotated tag objects, not their peeled commits. Missing tags can
  # hide a newer hold, so any discrepancy blocks discovery.
  raw = run("gh", "api", "--paginate", "--slurp",
            f"repos/{PARENT}/git/matching-refs/tags/narupilot/staging-ledger/")
  try:
    pages = json.loads(raw)
    remote = {}
    for page in pages:
      if not isinstance(page, list):
        raise IntakeError("invalid remote ledger tag listing")
      for item in page:
        ref, obj = item["ref"], item["object"]
        if not ref.startswith(PREFIX) or obj["type"] != "tag" or ref in remote:
          raise IntakeError("invalid remote ledger tag")
        remote[ref] = sha(obj["sha"])
  except (ValueError, TypeError, KeyError) as exc:
    raise IntakeError("invalid remote ledger tag listing") from exc
  local = {}
  for line in run("git", "for-each-ref", "--format=%(refname) %(objectname)", PREFIX, cwd=parent).splitlines():
    ref, obj = line.split()
    local[ref] = sha(obj)
  if not remote or remote != local:
    raise IntakeError("parent ledger tags missing or changed; fetch all protected ledger tags")
  ledger = load_parent_ledger(parent)
  entries = ledger._ledger_snapshot_entries(parent)
  if not entries:
    raise IntakeError("parent has no validated ledger snapshot")
  tips = [e for e in entries if not any(
    e is not other and ledger._ancestor(parent, e["commit"], other["commit"]) for other in entries)]
  if len(tips) != 1:
    raise IntakeError("parent ledger has no unique tip")
  data = tips[0]["ledger"]
  if not data["accepted_baselines"]:
    raise IntakeError("parent ledger has no accepted baseline")
  accepted = sha(data["accepted_baselines"][-1]["source_sha"])
  holds = ledger._holds_for(data, accepted)
  if holds:
    raise IntakeError("parent safety hold: " + ", ".join(h["observation_id"] for h in holds))
  if remote_tip(PARENT, "upstream") != accepted:
    raise IntakeError("parent upstream does not match the latest accepted ledger baseline")
  return accepted


def pin_at(source_sha):
  tree = api(f"repos/{SOURCE}/git/trees/{sha(source_sha)}")
  entries = [e for e in tree.get("tree", []) if e.get("path") == "opendbc_repo"]
  if tree.get("truncated") or len(entries) != 1 or entries[0].get("mode") != "160000" or entries[0].get("type") != "commit":
    raise IntakeError("accepted source does not contain the expected opendbc gitlink")
  return sha(entries[0].get("sha"))


def classify(files):
  # Unknown files are treated conservatively. All changes still require review.
  groups = {"safety": [], "other": []}
  for file in files:
    path = file.get("filename")
    if not isinstance(path, str) or not path:
      raise IntakeError("invalid changed file record")
    paths = [path, file.get("previous_filename", "")]
    sensitive = any(any(term in p.lower() for term in
                        ("safety", "panda", "control", "firmware", "can/", "dbc/"))
                    for p in paths)
    groups["safety" if sensitive else "other"].append(path)
  return groups


def discover(parent, mirror_ref="HEAD", opendbc_repo=None):
  source = accepted_parent(parent)
  master = remote_tip(SOURCE, "master")
  if not ancestor(SOURCE, source, master):
    raise IntakeError("accepted parent source is not on official sunnypilot master")
  pin = pin_at(source)
  dbc_master = remote_tip(DBC, "master")
  if not ancestor(DBC, pin, dbc_master):
    raise IntakeError("opendbc gitlink is not on official opendbc master")
  baseline = sha(run("git", "rev-parse", "--verify", f"{mirror_ref}^{{commit}}", cwd=opendbc_repo))
  if not ancestor(DBC, baseline, pin):
    raise IntakeError("opendbc pin would rewind or diverge from the mirror")
  files = []
  if baseline != pin:
    comparison = api(f"repos/{DBC}/compare/{baseline}...{pin}")
    files = comparison.get("files")
    if not isinstance(files, list) or len(files) >= 300:
      raise IntakeError("complete opendbc changed-file list unavailable")
  return {"source_sha": source, "opendbc_sha": pin, "changed": baseline != pin,
          "mirror_sha": baseline, "source_master_sha": master, "opendbc_master_sha": dbc_master,
          "changes": classify(files), "safety_review_required": baseline != pin}


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--parent-repo", type=Path, required=True)
  parser.add_argument("--opendbc-repo", type=Path, default=Path.cwd())
  parser.add_argument("--mirror-ref", default="HEAD")
  args = parser.parse_args()
  try:
    print(json.dumps(discover(args.parent_repo, args.mirror_ref, args.opendbc_repo), sort_keys=True))
  except (IntakeError, OSError, ValueError, KeyError, RuntimeError) as exc:
    print(f"opendbc intake blocked: {exc}", file=sys.stderr)
    return 1
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
