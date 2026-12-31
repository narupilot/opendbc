"""Build a reviewable dev-source merge without executing candidate code."""
import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from patch_stack import OPS, PREFIXES, ROOT, baselines, files, git, oid, replay, require, validate_changes


def tree(rows):
  data = b"".join(meta+b"\t"+name.encode()+b"\0" for name,meta in rows.items())
  git("read-tree","--empty")
  git("update-index","-z","--index-info",data=data)
  return git("write-tree").decode().strip()


def blob(data):
  return b"100644 blob "+git("hash-object","-w","--stdin",data=data).strip()


# Reviewed sunnypilot/opendbc d37d7157: only the inherited macOS matrix changes.
# Pin entire Git trees (names, modes and bytes), never a path or a branch pattern.
REVIEWED_WORKFLOW_CHANGES = {
  ("12f75e36404721587001608b8f7bc13c01951a84", "083e61b9ef012842c1da5c52e32aea3ca73263ce"),
}
ACTIVE = ".github/workflows/"
ARCHIVE = ".github/inherited-disabled/"


def check_workflows(snapshot, candidate=None):
  pin = oid(snapshot["opendbc_sha"])
  mirror = oid("origin/upstream")
  require(mirror == snapshot["mirror_sha"], "stale mirror")
  def directory(ref, path):
    return git("rev-parse", ref+":"+path.rstrip("/")).decode().strip()
  target = directory(pin, ACTIVE)
  old = oid("origin/dev-source")
  for before in (directory(mirror, ACTIVE), directory(old, ARCHIVE)):
    require(before == target or (before, target) in REVIEWED_WORKFLOW_CHANGES,
            "unreviewed inherited workflow change: "+before+" -> "+target)
  if candidate:
    require(directory(candidate, ARCHIVE) == target, "wrong disabled workflow inventory")
    require(directory(candidate, ACTIVE) == directory(old, ACTIVE), "active workflows changed")


def operations(current, upstream):
  ops = {p:v for p,v in current.items() if (p in OPS or p.startswith(PREFIXES)) and not p.startswith(ARCHIVE)}
  for path, meta in upstream.items():
    if path.startswith(ACTIVE):
      require(meta.startswith((b"100644 blob ", b"100755 blob ")), "invalid inherited workflow entry")
      ops[ARCHIVE + path[len(ACTIVE):]] = meta
  return ops


def commit(product, parents, subject):
  stamp = git("show", "-s", "--format=%ct", parents[0]).decode().strip()
  env = os.environ.copy()
  for prefix in ("GIT_AUTHOR_", "GIT_COMMITTER_"):
    env.update({prefix+"NAME": "narupilot", prefix+"EMAIL": "github-actions[bot]@users.noreply.github.com",
                prefix+"DATE": "@"+stamp+" +0000"})
  args = ["git", "-c", "commit.gpgsign=false", "commit-tree", product]
  for parent in parents:
    args.extend(("-p", parent))
  return subprocess.check_output([*args, "-m", subject], env=env).decode().strip()


def write_tree(rows):
  # Alternate index only during plumbing. Never leak it to git-am's fresh repo.
  with tempfile.TemporaryDirectory() as tmp:
    previous = os.environ.get("GIT_INDEX_FILE")
    try:
      os.environ["GIT_INDEX_FILE"] = str(Path(tmp)/"index")
      return tree(rows)
    finally:
      if previous is None:
        del os.environ["GIT_INDEX_FILE"]
      else:
        os.environ["GIT_INDEX_FILE"] = previous


def candidate(old, info, predecessor=None):
  """Rebuild even historical proposals from the protected parent, never from a PR's files."""
  new = info["base"]
  config = baselines(old)
  git("merge-base", "--is-ancestor", config["dev"]["base"], new)
  config["dev"] = info
  source = files(new)
  ops = operations(files(old), source)
  ops[ROOT+"baselines.json"] = blob((json.dumps(config, indent=2)+"\n").encode())
  ops["docs/README.upstream.md"] = source["README.md"]
  seed = commit(write_tree(ops), [old], "Rehearse pin")
  product = replay(seed, "dev", verify=False)
  merged = write_tree({**files(product["tree"]), **ops})
  parents = [old, new] + ([predecessor] if predecessor else [])
  return commit(merged, parents, "Integrate accepted opendbc "+new)


def prepare(snapshot, predecessor=None):
  old = oid("origin/dev-source")
  new = oid(snapshot["opendbc_sha"])
  require(snapshot["mirror_sha"] == oid("origin/upstream"), "stale mirror")
  require(snapshot["dev_sha"] == old, "stale dev-source")
  git("merge-base", "--is-ancestor", snapshot["mirror_sha"], new)
  info = dict(base=new, parent_source=snapshot["source_sha"])
  if baselines(old)["dev"] == info:
    print("No dev pin change")
    return None
  check_workflows(snapshot)
  rev = candidate(old, info, predecessor)
  validate_changes(old, rev, "dev", old)
  result = replay(rev, "dev")
  check_workflows(snapshot, rev)
  git("update-ref", "refs/heads/candidate", rev)
  git("bundle", "create", "candidate.bundle", "refs/heads/candidate", "^"+old)
  print(json.dumps({"previous": old, "commit": rev, **result}))
  return rev


if __name__ == "__main__":
  parser = argparse.ArgumentParser()
  parser.add_argument("snapshot", type=Path)
  parser.add_argument("--check-candidate")
  args = parser.parse_args()
  snapshot = json.loads(args.snapshot.read_bytes())
  if args.check_candidate:
    check_workflows(snapshot, args.check_candidate)
  else:
    prepare(snapshot)
