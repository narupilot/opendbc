#!/usr/bin/env python3
"""Publish a validated opendbc tree. Run only in the trusted publishing job."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

REPO = "narupilot/opendbc"
FIELDS = ("channel", "source", "base", "parent_source", "patchset", "tree")
ASSETS = ("source.tar.gz", "release.json", "SHA256SUMS")


def run(*args, data=None, check=True):
  p = subprocess.run(args, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
  if check and p.returncode:
    raise RuntimeError(f"{args[0]} {args[1]} failed: {p.stderr.decode(errors='replace').strip()}")
  return p


def git(*args, data=None):
  return run("git", *args, data=data).stdout.decode().strip()


def canonical(obj):
  return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def digest(data):
  return hashlib.sha256(data).hexdigest()


def release_tag(inputs):
  return "narupilot-" + inputs["channel"] + "-" + digest(canonical(inputs))


def remote_ref(ref):
  lines = git("ls-remote", "origin", ref).splitlines()
  if not lines:
    return None
  if len(lines) != 1 or lines[0].split()[1] != ref:
    raise RuntimeError("Unexpected remote ref response")
  return lines[0].split()[0]


def fetch_ref(ref):
  # Fetch only the named ref from origin. Never push to upstream.
  git("fetch", "--no-tags", "origin", ref)
  return git("rev-parse", "FETCH_HEAD")


def manifest(inputs, commit):
  return {"schema": 1, **inputs, "commit": commit, "tag": release_tag(inputs)}


def artifacts(inputs, commit):
  # Archive the immutable commit, whose timestamp is fixed at creation.
  archive = run("git", "archive", "--format=tar", commit).stdout
  buffer = io.BytesIO()
  with gzip.GzipFile(filename="", mode="wb", compresslevel=9, fileobj=buffer, mtime=0) as stream:
    stream.write(archive)
  files = {"source.tar.gz": buffer.getvalue(),
           "release.json": canonical(manifest(inputs, commit))}
  files["SHA256SUMS"] = "".join(f"{digest(files[n])}  {n}\n" for n in sorted(files)).encode()
  return files


class GitHub:
  def api(self, endpoint):
    p = run("gh", "api", f"repos/{REPO}/{endpoint}", check=False)
    if p.returncode:
      if b"HTTP 404" in p.stderr:
        return None
      raise RuntimeError(p.stderr.decode(errors="replace"))
    return json.loads(p.stdout)

  def release(self, tag):
    # The by-tag endpoint can omit drafts. Authenticated listing includes them.
    pages = run("gh", "api", "--paginate", "--slurp",
                f"repos/{REPO}/releases?per_page=100").stdout
    matches = [r for page in json.loads(pages) for r in page if r["tag_name"] == tag]
    if len(matches) > 1:
      raise RuntimeError("Ambiguous release tag")
    return matches[0] if matches else None

  def create(self, tag, directory, dev):
    run("gh", "release", "create", tag, "--repo", REPO, "--verify-tag", "--draft",
        *(["--prerelease"] if dev else []), "--title", tag, "--notes",
        "Validated narupilot opendbc source.", *[str(directory / n) for n in ASSETS])

  def download_asset(self, asset):
    return run("gh", "api", "-H", "Accept: application/octet-stream",
               f"repos/{REPO}/releases/assets/{asset['id']}").stdout

  def upload(self, tag, paths):
    release = self.release(tag)
    if not release or not release["draft"]:
      raise RuntimeError("Draft release missing")
    upload_url = release["upload_url"].split("{", 1)[0]
    for path in paths:
      run("gh", "api", "--method", "POST", "-H", "Content-Type: application/octet-stream",
          "--input", str(path), upload_url + "?name=" + path.name)

  def publish(self, tag):
    release = self.release(tag)
    if not release:
      raise RuntimeError("Draft release missing")
    run("gh", "api", "--method", "PATCH", f"repos/{REPO}/releases/{release['id']}", "-F", "draft=false")


def verify_release(gh, inputs, commit, *, published=False):
  tag = release_tag(inputs)
  # GitHub may list the previous draft state immediately after a write.
  for delay in (0, 1, 2, 4, 8):
    if delay:
      time.sleep(delay)
    release = gh.release(tag)
    if release is not None and (not published or not release["draft"]):
      break
  else:
    raise RuntimeError("Release missing or publication not visible")
  verify_assets(gh, release, inputs, commit)
  return release


def verify_assets(gh, release, inputs, commit, *, allow_missing=False):
  if bool(release["prerelease"]) != (inputs["channel"] == "dev"):
    raise RuntimeError("Release prerelease flag mismatch")
  names = [a["name"] for a in release["assets"]]
  if (len(names) != len(set(names)) or not set(names) <= set(ASSETS)
      or (not allow_missing and set(names) != set(ASSETS))):
    raise RuntimeError("Release assets mismatch")
  expected = artifacts(inputs, commit)
  for asset in release["assets"]:
    if gh.download_asset(asset) != expected[asset["name"]]:
      raise RuntimeError("Release asset integrity mismatch")


def complete_draft(gh, inputs, commit):
  tag = release_tag(inputs)
  expected = artifacts(inputs, commit)
  with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    for name, content in expected.items():
      (root / name).write_bytes(content)
    release = gh.release(tag)
    if release is None:
      gh.create(tag, root, inputs["channel"] == "dev")
    else:
      names = [a["name"] for a in release["assets"]]
      if len(names) != len(set(names)) or not set(names) <= set(ASSETS):
        raise RuntimeError("Unexpected release assets")
      for asset in release["assets"]:
        if gh.download_asset(asset) != expected[asset["name"]]:
          raise RuntimeError("Release asset integrity mismatch")
      missing = [root / name for name in ASSETS if name not in names]
      if missing:
        if not release["draft"]:
          raise RuntimeError("Published release has missing assets")
        gh.upload(tag, missing)
    return verify_release(gh, inputs, commit)


def make_commit(inputs, previous):
  source = inputs["source"]
  parents = list(dict.fromkeys(p for p in (previous, source) if p))
  # Fixed identity and timestamp make a retry deterministic.
  stamp = git("show", "-s", "--format=%ct", source)
  env = os.environ.copy()
  env.update(GIT_AUTHOR_NAME="narupilot publisher", GIT_AUTHOR_EMAIL="publisher@narupilot.invalid",
             GIT_COMMITTER_NAME="narupilot publisher", GIT_COMMITTER_EMAIL="publisher@narupilot.invalid",
             GIT_AUTHOR_DATE=f"@{stamp} +0000", GIT_COMMITTER_DATE=f"@{stamp} +0000")
  args = ["git", "commit-tree", inputs["tree"]]
  for parent in parents:
    args.extend(["-p", parent])
  p = subprocess.run(args, input=canonical(manifest(inputs, "")), stdout=subprocess.PIPE,
                     stderr=subprocess.PIPE, env=env)
  if p.returncode:
    raise RuntimeError(p.stderr.decode(errors="replace"))
  return p.stdout.decode().strip()


def verify_commit(inputs, commit):
  parents = git("show", "-s", "--format=%P", commit).split()
  if len(parents) == 1 and parents[0] == inputs["source"]:
    previous = None
  elif len(parents) == 2 and parents[1] == inputs["source"]:
    previous = parents[0]
  else:
    raise RuntimeError("Release commit parents mismatch")
  parents = list(dict.fromkeys(p for p in (previous, inputs["source"]) if p))
  stamp = git("show", "-s", "--format=%ct", inputs["source"])
  identity = f"narupilot publisher <publisher@narupilot.invalid> {stamp} +0000"
  headers = [f"tree {inputs['tree']}", *[f"parent {p}" for p in parents],
             f"author {identity}", f"committer {identity}"]
  expected = ("\n".join(headers) + "\n\n").encode() + canonical(manifest(inputs, ""))
  if run("git", "cat-file", "commit", commit).stdout != expected:
    raise RuntimeError("Release commit provenance mismatch")


def reusable_release(inputs, gh, old):
  if not old or git("rev-parse", old + "^{tree}") != inputs["tree"]:
    return None
  try:
    prior = json.loads(git("show", "-s", "--format=%B", old))
    prior_inputs = {k: prior[k] for k in FIELDS}
    valid = prior == manifest(prior_inputs, "")
  except (ValueError, KeyError, TypeError):
    return None
  if not valid or any(prior_inputs[k] != inputs[k] for k in FIELDS if k != "source"):
    return None
  ancestor = run("git", "merge-base", "--is-ancestor", prior_inputs["source"], inputs["source"], check=False)
  if ancestor.returncode == 1:
    return None
  if ancestor.returncode:
    raise RuntimeError("Release source ancestry could not be verified")
  tag = release_tag(prior_inputs)
  target = remote_ref("refs/tags/" + tag)
  if target is None:
    return None
  if target != old:
    raise RuntimeError("Release tag target mismatch")
  verify_commit(prior_inputs, old)
  release = gh.release(tag)
  if release is None:
    return None
  if release["draft"]:
    verify_assets(gh, release, prior_inputs, old, allow_missing=True)
    return None
  verify_release(gh, prior_inputs, old, published=True)
  return tag


def verify_existing(inputs, gh=None):
  gh = gh or GitHub()
  url = git("remote", "get-url", "--push", "origin")
  if url not in (f"https://github.com/{REPO}.git", f"https://github.com/{REPO}"):
    raise RuntimeError("Origin must be the narupilot/opendbc repository")
  branch = "dev" if inputs["channel"] == "dev" else "main"
  ref = "refs/heads/" + branch
  old = remote_ref(ref)
  if old is None:
    return None
  # Fetch objects only. Do not update FETCH_HEAD, tracking refs or tags.
  if run("git", "cat-file", "-e", old + "^{commit}", check=False).returncode:
    git("fetch", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules", "--refmap=", "origin", ref)
  if remote_ref(ref) != old:
    raise RuntimeError("Deployment branch changed during verification")
  tag = reusable_release(inputs, gh, old)
  if tag and (remote_ref(ref) != old or remote_ref("refs/tags/" + tag) != old):
    raise RuntimeError("Remote changed before reuse")
  return tag


def execute(inputs, gh=None, *, authorize=None):
  gh = gh or GitHub()
  branch = "dev" if inputs["channel"] == "dev" else "main"
  source_ref = "refs/heads/" + branch + "-source"
  deploy_ref = "refs/heads/" + branch
  tag = release_tag(inputs)
  tag_ref = "refs/tags/" + tag
  url = git("remote", "get-url", "--push", "origin")
  if url not in (f"https://github.com/{REPO}.git", f"https://github.com/{REPO}"):
    raise RuntimeError("Origin must be the narupilot/opendbc repository")
  if not os.environ.get("GH_TOKEN"):
    raise RuntimeError("GH_TOKEN is required")
  if remote_ref(source_ref) != inputs["source"]:
    raise RuntimeError("Source branch changed")
  if fetch_ref(source_ref) != inputs["source"]:
    raise RuntimeError("Source branch changed during fetch")
  if git("cat-file", "-t", inputs["tree"]) != "tree":
    raise RuntimeError("Invalid product tree")
  if git("ls-tree", "-r", "--name-only", inputs["tree"], ".github/workflows"):
    raise RuntimeError("Deployment tree contains workflows")
  old = remote_ref(deploy_ref)
  if old and fetch_ref(deploy_ref) != old:
    raise RuntimeError("Deployment branch changed during fetch")
  prior_tag = reusable_release(inputs, gh, old)
  if prior_tag:
    if (remote_ref(source_ref) != inputs["source"] or remote_ref(deploy_ref) != old
        or remote_ref("refs/tags/" + prior_tag) != old):
      raise RuntimeError("Remote changed before reuse")
    return prior_tag
  existing_tag = remote_ref(tag_ref)
  if existing_tag:
    commit = fetch_ref(tag_ref)
    if commit != existing_tag:
      raise RuntimeError("Release tag changed during fetch")
    if git("cat-file", "-t", commit) != "commit":
      raise RuntimeError("Release tag must be lightweight")
    if git("rev-parse", commit + "^{tree}") != inputs["tree"]:
      raise RuntimeError("Existing tag tree mismatch")
    if commit != old and commit != make_commit(inputs, old):
      raise RuntimeError("Release tag is outside deployment history")
    verify_commit(inputs, commit)
    # Require the tagged commit to carry the exact input provenance.
    if git("show", "-s", "--format=%B", commit) != canonical(manifest(inputs, "")).decode().strip():
      raise RuntimeError("Existing tag provenance mismatch")
  else:
    commit = make_commit(inputs, old)
    if authorize:
      authorize()
    if remote_ref(source_ref) != inputs["source"] or remote_ref(deploy_ref) != old:
      raise RuntimeError("Remote changed before publication")
    # The immutable tag makes the commit available to the draft release.
    git("push", "origin", f"{commit}:{tag_ref}")
  release = complete_draft(gh, inputs, commit)
  if (remote_ref(source_ref) != inputs["source"] or remote_ref(deploy_ref) != old
      or remote_ref(tag_ref) != commit):
    raise RuntimeError("Remote changed before deployment")
  if release["draft"]:
    if authorize:
      authorize()
    if remote_ref(source_ref) != inputs["source"] or remote_ref(deploy_ref) != old or remote_ref(tag_ref) != commit:
      raise RuntimeError("Remote changed before publishing assets")
    gh.publish(tag)
    if verify_release(gh, inputs, commit, published=True)["draft"]:
      raise RuntimeError("Release still a draft")
  if remote_ref(source_ref) != inputs["source"]:
    raise RuntimeError("Source branch changed before deployment")
  if old != commit and (not old or run("git", "merge-base", "--is-ancestor", commit, old, check=False).returncode):
    if remote_ref(deploy_ref) != old or remote_ref(tag_ref) != commit:
      raise RuntimeError("Remote changed before deployment")
    if authorize:
      authorize()
    if remote_ref(source_ref) != inputs["source"] or remote_ref(deploy_ref) != old or remote_ref(tag_ref) != commit:
      raise RuntimeError("Remote changed before deployment push")
    git("push", "origin", f"{commit}:{deploy_ref}")
  return tag


def main():
  parser = argparse.ArgumentParser()
  parser.add_argument("--verify-existing", action="store_true")
  parser.add_argument("--channel", required=True, choices=("dev", "stable"))
  for field in FIELDS[1:]:
    parser.add_argument("--" + field.replace("_", "-"), required=True)
  inputs = vars(parser.parse_args())
  verify_only = inputs.pop("verify_existing")
  for field in FIELDS[1:]:
    size = 64 if field == "patchset" else 40
    if not re.fullmatch(r"[0-9a-f]{" + str(size) + "}", inputs[field]):
      parser.error(f"Invalid {field}")
  if verify_only:
    tag = verify_existing(inputs)
    if tag is None:
      raise SystemExit(3)
    print(tag)
  else:
    print(execute(inputs))


if __name__ == "__main__":
  main()
