"""Canonical git-am replay and channel verification for narupilot/opendbc."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


ROOT = "narupilot/patches/"
CHANNELS = {"dev":"dev-source", "stable":"main-source"}
OPS = ("AGENTS.md", "README.md", "ROADMAP.md", "CONTRIBUTING.md", "docs/README.upstream.md",
       "docs/operations.md", "docs/migration.md", "docs/patch-development.md", "docs/upstream-policy.md")
PREFIXES = (ROOT, "docs/patches/", "scripts/narupilot/", "tests/narupilot/", ".github/workflows/", ".github/inherited-disabled/")


def git(*args, cwd=None, data=None):
  return subprocess.check_output(["git", *args], cwd=cwd, input=data)


def require(check, detail):
  if not check:
    raise ValueError(detail)


def oid(ref):
  return git("rev-parse", "--verify", ref+"^{commit}").decode().strip()


def read(ref, path):
  return git("show", f"{ref}:{path}")


def files(ref):
  out = {}
  for line in git("ls-tree", "-rz", ref).split(b"\0"):
    if line:
      meta, name = line.split(b"\t", 1)
      out[name.decode()] = meta
  return out


def selected(rows, series, channel):
  order = []
  for raw in series.splitlines():
    key = raw.strip()
    if not key or key.startswith("#"):
      continue
    require(key in rows and key.split("@")[0] not in {k.split("@")[0] for k in order}, "missing/duplicate " + key)
    row = rows[key]
    require(isinstance(row["depends_on"], list) and set(row["depends_on"]) <= set(order), "dependency order: "+key)
    require(channel != "stable" or row["approval"]["status"] == "approved", "unapproved "+key)
    order.append(key)
  return order


def catalog(ref):
  data = json.loads(read(ref, ROOT+"catalog.json"))
  require(data["schema_version"] == 1, "schema")
  rows = {}
  ids = set()
  for item in data["patches"]:
    name = item["id"]
    require(re.fullmatch("[a-z0-9][a-z0-9._-]*", name) and name not in ids and item["versions"], name)
    ids.add(name)
    for row in item["versions"]:
      v = row["version"]
      key = name+"@"+v
      path = f"versions/{name}/{v}.patch"
      require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", v) and row["file"] == path and key not in rows, key)
      b = read(ref, ROOT+path)
      require(hashlib.sha256(b).hexdigest() == row["sha256"], "digest: "+key)
      require(re.fullmatch("[0-9a-f]{40}", row["source_commit"]) and b.startswith(b"From "+row["source_commit"].encode()+b" "), key)
      require(row["approval"]["status"] in ("approved","experimental","pending"), key)
      rows[key] = row
  require({p for p in files(ref) if p.startswith(ROOT+"versions/")} == {ROOT+r["file"] for r in rows.values()}, "orphan patch")
  return rows


def validate_changes(old, new, channel, dev):
  before, after = catalog(old), catalog(new)
  other = "stable" if channel == "dev" else "dev"
  require(read(old, ROOT+other+".series") == read(new, ROOT+other+".series"), "other channel series")
  a, b = [json.loads(read(r, ROOT+"baselines.json")) for r in (old, new)]
  require(a[other] == b[other], "other channel baseline")
  for key, row in before.items():
    require(key in after and (after[key] == row or (channel == "stable" and row["approval"]["status"] != "approved"
            and after[key] == dict(row, approval={"status":"approved"}))), "immutable "+key)
  if channel == "dev":
    require(all(row["approval"]["status"] != "approved" for key,row in after.items() if key not in before), "dev cannot approve")
  else:
    dev_rows = catalog(dev)
    for key, row in after.items():
      if before.get(key) != row:
        require(key in dev_rows and row == dict(dev_rows[key], approval={"status":"approved"}), "different from Dev "+key)


def index(rows, orders):
  lines = ["# 패치 카탈로그", "", "|패치|Dev 선택|Stable 선택|SHA-256|", "|---|---|---|---|"]
  for key, row in sorted(rows.items()):
    flags = ["✓" if key in orders[c] else "—" for c in CHANNELS]
    lines.append(f"|[{key}](../../{ROOT}{row['file']})|{flags[0]}|{flags[1]}|`{row['sha256']}`|")
  return "\n".join(lines)+"\n"


def replay(source, channel, *, verify=True):
  source = oid(source)
  rows = catalog(source)
  orders = {c:selected(rows,read(source, ROOT+c+".series").decode(),c) for c in CHANNELS}
  require(index(rows,orders).encode() == read(source, "docs/patches/README.md"), "catalog docs drift")
  base_info = json.loads(read(source, ROOT+"baselines.json"))[channel]
  base = base_info["base"]
  require(oid(base) == base and re.fullmatch("[0-9a-f]{40}",base_info["parent_source"]), "invalid baseline")
  if verify:
    git("merge-base","--is-ancestor",base,source)
  with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    git("init","-q",cwd=root)
    objects = Path(git("rev-parse","--git-path","objects").decode().strip()).resolve()
    (root/".git/objects/info/alternates").write_text(str(objects)+"\n")
    git("checkout","-q","--detach",base,cwd=root)
    stack = []
    for key in orders[channel]:
      row = rows[key]
      patch = read(source, ROOT+row["file"])
      try:
        git("-c","user.name=Patch verifier","-c","user.email=verifier@localhost","am","--no-gpg-sign",cwd=root,data=patch)
      except subprocess.CalledProcessError as err:
        duplicate = subprocess.run(["git","apply","--reverse","--check"],cwd=root,input=patch,capture_output=True).returncode == 0
        raise ValueError(key+(": already present" if duplicate else ": conflict")) from err
      paths = git("diff","--name-only","-z","HEAD^","HEAD",cwd=root).decode().strip("\0").split("\0")
      require(all(p.startswith(("opendbc/","examples/")) for p in paths), "invalid product paths: "+str(paths))
      stack.append([key,row["sha256"],row["depends_on"]])
    git("rm","-qr","--ignore-unmatch",".github/workflows",cwd=root)
    tree = git("write-tree",cwd=root).decode().strip()
    pack = git("pack-objects","--stdout","--revs",cwd=root,data=f"{tree}\n^{base}\n".encode())
    git("index-pack","--stdin",data=pack)
  if verify:
    actual, expected = files(source), files(tree)
    for p in set(actual) | set(expected):
      if not (p in OPS or p.startswith(PREFIXES)):
        require(actual.get(p)==expected.get(p), "tree mismatch: "+p)
    require(read(source,"docs/README.upstream.md")==read(base,"README.md"),"upstream documentation changed")
    disabled = {p.replace("workflows/","inherited-disabled/"):v for p,v in files(base).items() if p.startswith(".github/workflows/")}
    require(disabled=={p:v for p,v in actual.items() if p.startswith(".github/inherited-disabled/")}, "workflow inventory")
  return dict(source=source, tree=tree, patchset=hashlib.sha256(json.dumps(stack).encode()).hexdigest(), **base_info)


if __name__ == "__main__":
  parser = argparse.ArgumentParser()
  parser.add_argument("command", choices=["verify","render","prepare"])
  parser.add_argument("--source",default="HEAD")
  parser.add_argument("--previous")
  parser.add_argument("--dev",default="origin/dev-source")
  parser.add_argument("--channel",choices=list(CHANNELS),default="dev")
  args = parser.parse_args()
  if args.command == "render":
    records = catalog(args.source)
    Path("docs/patches/README.md").write_text(index(records,{c:selected(records,read(args.source, ROOT+c+".series").decode(),c) for c in CHANNELS}))
  else:
    if args.previous:
      validate_changes(args.previous,args.source,args.channel,args.dev)
    result = replay(args.source,args.channel,verify=args.command=="verify")
    print(json.dumps(result))
    if os.getenv("GITHUB_OUTPUT"):
      with open(os.environ["GITHUB_OUTPUT"],"a") as f:
        for k,v in result.items():
          print(f"{k}={v}",file=f)
