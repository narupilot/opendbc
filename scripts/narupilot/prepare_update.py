"""Build a reviewable dev-source merge without executing candidate code."""
import argparse
import json
import os
from pathlib import Path

from patch_stack import OPS, PREFIXES, ROOT, files, git, oid, read, replay, require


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


def prepare(snapshot):
  old = oid("origin/dev-source")
  new = oid(snapshot["opendbc_sha"])
  require(snapshot["mirror_sha"] == oid("origin/upstream"), "stale mirror")
  git("merge-base","--is-ancestor",snapshot["mirror_sha"],new)
  config = json.loads(read(old,ROOT+"baselines.json"))
  git("merge-base","--is-ancestor",config["dev"]["base"],new)
  info = dict(base=new,parent_source=snapshot["source_sha"])
  if config["dev"] == info:
    print("No dev pin change")
    return
  config["dev"] = info
  check_workflows(snapshot)
  source = files(new)
  ops = operations(files(old), source)
  ops[ROOT+"baselines.json"] = blob((json.dumps(config,indent=2)+"\n").encode())
  ops["docs/README.upstream.md"] = source["README.md"]
  seed = git("commit-tree",tree(ops),"-p",old,"-m","Rehearse pin").decode().strip()
  index = os.environ.pop("GIT_INDEX_FILE")
  product = replay(seed, "dev", verify=False)
  os.environ["GIT_INDEX_FILE"] = index
  merged = tree({**files(product["tree"]),**ops})
  stamp = git("show","-s","--format=%ct",old).decode().strip()
  os.environ["GIT_AUTHOR_DATE"] = os.environ["GIT_COMMITTER_DATE"] = "@"+stamp+" +0000"
  rev = git("commit-tree",merged,"-p",old,"-p",new,"-m","Integrate accepted opendbc "+new).decode().strip()
  os.environ.pop("GIT_INDEX_FILE")
  replay(rev,"dev")
  check_workflows(snapshot, rev)
  git("update-ref","refs/heads/candidate",rev)
  git("bundle","create","candidate.bundle","refs/heads/candidate","^"+old)
  print(json.dumps({"previous":old,"commit":rev,**info}))


if __name__ == "__main__":
  import tempfile
  parser = argparse.ArgumentParser()
  parser.add_argument("snapshot", type=Path)
  parser.add_argument("--check-candidate")
  args = parser.parse_args()
  snapshot = json.loads(args.snapshot.read_bytes())
  if args.check_candidate:
    check_workflows(snapshot, args.check_candidate)
  else:
    with tempfile.TemporaryDirectory() as tmp:
      os.environ["GIT_INDEX_FILE"] = str(Path(tmp)/"index")
      prepare(snapshot)
