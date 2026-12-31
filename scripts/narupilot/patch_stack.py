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


def load_json(ref, path):
  def unique(pairs):
    result = {}
    for key, value in pairs:
      require(key not in result, "duplicate JSON key: "+key)
      result[key] = value
    return result
  return json.loads(read(ref, path), object_pairs_hook=unique)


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
  data = load_json(ref, ROOT+"catalog.json")
  require(set(data) == {"schema_version", "patches"} and data["schema_version"] == 1, "schema")
  entries = {p: meta for p, meta in files(ref).items() if p.startswith(ROOT)}
  require(all(meta.startswith(b"100644 blob ") for meta in entries.values()), "invalid catalog file mode")
  rows = {}
  ids = set()
  for item in data["patches"]:
    require(set(item) == {"id", "versions"}, "invalid patch entry")
    name = item["id"]
    require(re.fullmatch("[a-z0-9][a-z0-9._-]*", name) and name not in ids and item["versions"], name)
    ids.add(name)
    for row in item["versions"]:
      require(set(row) == {"version", "file", "source_commit", "sha256", "depends_on", "approval"} and
              set(row["approval"]) == {"status"}, "invalid version entry")
      v = row["version"]
      key = name+"@"+v
      path = f"versions/{name}/{v}.patch"
      require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", v) and row["file"] == path and key not in rows, key)
      b = read(ref, ROOT+path)
      require(hashlib.sha256(b).hexdigest() == row["sha256"], "digest: "+key)
      require(re.fullmatch("[0-9a-f]{40}", row["source_commit"]) and b.split(b"\n", 1)[0] ==
              b"From "+row["source_commit"].encode()+b" Mon Sep 17 00:00:00 2001", key)
      require(row["approval"]["status"] in ("approved","experimental","pending"), key)
      rows[key] = row
  require(set(entries) == {ROOT+p for p in ("catalog.json", "baselines.json", "dev.series", "stable.series")} |
          {ROOT+r["file"] for r in rows.values()}, "unexpected or missing catalog file")
  for key, row in rows.items():
    deps = row["depends_on"]
    require(isinstance(deps, list) and all(isinstance(d, str) and d in rows and d != key for d in deps)
            and len(deps) == len(set(deps)), "invalid dependencies: "+key)
  return rows


def baselines(ref):
  data = load_json(ref, ROOT+"baselines.json")
  require(set(data) == set(CHANNELS), "invalid baseline channels")
  for channel, info in data.items():
    require(isinstance(info, dict) and set(info) == {"base", "parent_source"} and
            all(isinstance(v, str) and re.fullmatch("[0-9a-f]{40}", v) for v in info.values()),
            "invalid baseline: "+channel)
  return data


def ancestor(older, newer):
  return subprocess.run(["git", "merge-base", "--is-ancestor", older, newer], capture_output=True).returncode == 0


def validate_changes(old, new, channel, dev):
  before, after = catalog(old), catalog(new)
  require([key for key in after if key in before] == list(before), "catalog order changed")
  other = "stable" if channel == "dev" else "dev"
  require(read(old, ROOT+other+".series") == read(new, ROOT+other+".series"), "other channel series")
  a, b = [baselines(r) for r in (old, new)]
  require(a[other] == b[other], "other channel baseline")
  require(oid(b[channel]["base"]) == b[channel]["base"] and ancestor(a[channel]["base"], b[channel]["base"]),
          "baseline must advance from previous base")
  for key, row in before.items():
    require(key in after and (after[key] == row or (channel == "stable" and row["approval"]["status"] != "approved"
            and after[key] == dict(row, approval={"status":"approved"}))), "immutable "+key)
  if channel == "dev":
    require(all(row["approval"]["status"] != "approved" for key,row in after.items() if key not in before), "dev cannot approve")
  else:
    old_order = selected(before, read(old, ROOT+"stable.series").decode(), "stable")
    new_order = selected(after, read(new, ROOT+"stable.series").decode(), "stable")
    changed = {key for key,row in after.items() if before.get(key) != row}
    require(changed <= set(new_order), "unselected approval or catalog import")
    added = changed | (set(new_order) - set(old_order))
    if ([k for k in old_order if k in new_order] != [k for k in new_order if k in old_order]):
      added |= set(new_order)
    if added or old_order != new_order or a[channel] != b[channel]:
      old_files, new_files = files(old), files(new)
      for path in set(old_files) | set(new_files):
        if path in OPS or path.startswith(PREFIXES):
          if (path.startswith(ROOT) or path == "docs/patches/README.md" or
              (a[channel] != b[channel] and
               (path == "docs/README.upstream.md" or path.startswith(".github/inherited-disabled/")))):
            continue
          require(old_files.get(path) == new_files.get(path), "mixed Stable and operations: "+path)
    if added:
      dev_rows = catalog(dev)
      verified = selected(dev_rows, read(dev, ROOT+"dev.series").decode(), "dev")
      pending = list(added)
      seen = set()
      while pending:
        key = pending.pop()
        if key in seen:
          continue
        seen.add(key)
        require(key in verified, "not selected by verified Dev: "+key)
        require(after[key] == dict(dev_rows[key], approval={"status":"approved"}), "different from Dev "+key)
        pending.extend(after[key]["depends_on"])
      shared = set(verified) & set(new_order)
      require([k for k in verified if k in shared] == [k for k in new_order if k in shared],
              "Stable patch order differs from verified Dev")
      return sorted(added)
  return []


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
  base_info = baselines(source)[channel]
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
      previous = git("rev-parse", "HEAD", cwd=root).decode().strip()
      try:
        git("-c","user.name=Patch verifier","-c","user.email=verifier@localhost","am","--no-gpg-sign",cwd=root,data=patch)
      except subprocess.CalledProcessError as err:
        duplicate = subprocess.run(["git","apply","--reverse","--check"],cwd=root,input=patch,capture_output=True).returncode == 0
        raise ValueError(key+(": already present" if duplicate else ": conflict")) from err
      require(git("rev-list", "--count", previous+"..HEAD", cwd=root).strip() == b"1", "patch must contain one commit: "+key)
      paths = git("diff", "--no-renames", "--name-only", "-z", previous, "HEAD", cwd=root).decode().rstrip("\0").split("\0")
      require(all(p.startswith(("opendbc/", "examples/")) and
                  all(part not in ("", ".", "..", ".git") for part in p.split("/")) for p in paths),
              "invalid product paths: "+str(paths))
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
