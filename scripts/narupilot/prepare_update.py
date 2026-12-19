"""Build a reviewable dev-source merge without executing candidate code."""
import json
import os
from pathlib import Path
import sys

from patch_stack import OPS, PREFIXES, ROOT, files, git, oid, read, replay, require


def tree(rows):
  data = b"".join(meta+b"\t"+name.encode()+b"\0" for name,meta in rows.items())
  git("read-tree","--empty")
  git("update-index","-z","--index-info",data=data)
  return git("write-tree").decode().strip()


def blob(data):
  return b"100644 blob "+git("hash-object","-w","--stdin",data=data).strip()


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
  ops = {p:v for p,v in files(old).items() if p in OPS or p.startswith(PREFIXES)}
  ops[ROOT+"baselines.json"] = blob((json.dumps(config,indent=2)+"\n").encode())
  ops["docs/README.upstream.md"] = files(new)["README.md"]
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
  git("update-ref","refs/heads/candidate",rev)
  git("bundle","create","candidate.bundle","refs/heads/candidate","^"+old)
  print(json.dumps({"previous":old,"commit":rev,**info}))


if __name__ == "__main__":
  import tempfile
  with tempfile.TemporaryDirectory() as tmp:
    os.environ["GIT_INDEX_FILE"] = str(Path(tmp)/"index")
    prepare(json.loads(Path(sys.argv[1]).read_text()))
