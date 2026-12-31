"""Reconcile a protected source with its release, never deriving publication authority from a draft."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from github_ops import GitHub, REPO, WORKFLOW, WORKFLOW_PATH, trusted
from intake import PARENT, pin_at, run
from patch_stack import CHANNELS, ROOT, git, oid, replay, require, validate_changes
from pipeline import ensure_contract, note, parents
from channel_index import published
import publish


def check_parent(channel, source, base):
  if channel == "stable":
    raw = run("gh", "api", f"repos/{PARENT}/contents/narupilot-release.json?ref=main",
              "-H", "Accept: application/vnd.github.raw+json")
    parent = json.loads(raw)
    require(parent["channel"] == "stable" and parent["source_sha"] == source and pin_at(source) == base,
            "Stable is not paired with the installed parent")
  else:
    current = json.loads(subprocess.check_output(["bash", "scripts/narupilot/verify_parent.sh"]))
    require(current["source_sha"] == source and current["opendbc_sha"] == base and
            not current["changed"] and not current["pending"], "Dev no longer matches accepted parent")


def check_source(api, branch, source, trigger=None):
  trusted(api)
  require(source == api.tip(branch) == oid("origin/"+branch), "protected source moved")
  ensure_contract(source)
  state, run_id = api.ci(source, branch=branch)
  require(state == "success", f"source CI {run_id} is {state}")
  if trigger:
    require(trigger["workflow_id"] == WORKFLOW and trigger["path"] == WORKFLOW_PATH and
            trigger["head_repository"]["full_name"] == REPO and trigger["conclusion"] == "success" and
            trigger["id"] == run_id and trigger["head_sha"] == source and trigger["head_branch"] == branch and
            trigger["event"] in ("push", "workflow_dispatch"), "wrong or superseded source CI")
    require(api.api(f"actions/runs/{run_id}")["run_attempt"] == trigger["run_attempt"], "CI attempt changed")
  return run_id


def verify_promotion(api, previous, source):
  """Prove new and restored Stable refs were selected by a successful, protected Dev run."""
  dev = oid("origin/dev-source")
  added = validate_changes(previous, source, "stable", dev)
  if not added:
    return
  ensure_contract(dev)
  require(api.tip("dev-source") == dev, "Dev source moved")
  verified = dev
  state, run_id = api.ci(dev, branch="dev-source")
  if state == "awaiting CI":
    # GITHUB_TOKEN-only documentation merges have no push CI. Only an already
    # published identical product may supply its own exact, successful CI.
    record = dict(channel="dev", **replay(dev, "dev"))
    tag = publish.verify_existing(record)
    require(tag, "no published Dev proof for documentation-only head")
    receipt = published(oid("origin/dev"), dev, "dev")
    require(receipt["tag"] == tag, "Dev deployment changed during verification")
    verified = receipt["source"]
    validate_changes(previous, source, "stable", verified)
    state, run_id = api.ci(verified, branch="dev-source")
  require(state == "success" and api.tip("dev-source") == dev, "missing successful Dev CI at the verified source")
  note(f"Stable transition {', '.join(added)} · verified Dev {verified} · CI {run_id}")


def stable_review(api, merge, head):
  # Rulesets require CI and a PR. Verify the administrator decision and the
  # separate review of this exact patch revision even on scheduled recovery.
  matches = [p for p in api.all(f"commits/{merge}/pulls")
             if p["merge_commit_sha"] == merge and p["base"]["ref"] == "main-source" and p["merged_at"]]
  require(len(matches) == 1, "missing or ambiguous Stable approval PR")
  pr = api.api(f"pulls/{matches[0]['number']}")
  require(pr["merged"] and pr["merge_commit_sha"] == merge and pr["head"]["sha"] == head and
          pr["base"]["ref"] == "main-source" and pr["base"]["repo"]["full_name"] == REPO and
          pr["head"]["repo"]["full_name"] == REPO, "wrong Stable PR or revision")
  require(api.approved(pr), "missing independent Stable review")
  merger = pr["merged_by"]
  require((merger["type"] == "User" and api.permission(merger["login"]) == "admin") or api.approved(pr, admin=True),
          "no administrator decision on this Stable revision")
  note(f"Stable approval PR #{pr['number']} · {head}")


def verify_stable_history(api, source):
  # A later operations-only merge must not hide a pending promotion.
  installed = oid("origin/main")
  require(api.tip("main") == installed, "Stable deployment changed")
  previous = published(installed, source, "stable")["source"]
  for commit in git("rev-list", "--first-parent", "--reverse", previous+".."+source).decode().split():
    links = parents(commit)
    require(links and links[0] == previous, "Stable history diverged from the last release source")
    if git("diff", "--name-only", previous, commit, "--", ROOT):
      require(len(links) == 2, "Stable transition must use a normal merge")
      stable_review(api, commit, links[1])
      verify_promotion(api, previous, commit)
    previous = commit
  require(previous == source, "incomplete Stable history")


def publish_channel(api, channel, trigger=None):
  branch = CHANNELS[channel]
  source = oid("origin/"+branch)
  if trigger and trigger["head_sha"] != source:
    note("Source advanced. An obsolete CI cannot publish.")
    return
  trusted(api)
  inputs = dict(channel=channel, **replay(source, channel))
  # A historical, already published product is not a request to publish it again.
  # Only this read-only path may validate it after the parent has advanced.
  tag = publish.verify_existing(inputs)
  if tag:
    require(api.tip(branch) == source, "source moved during audit")
    note(f"{channel} · verified existing release {tag}. No publication.")
    return

  run_id = check_source(api, branch, source, trigger)
  if channel == "dev":
    validate_changes(oid(source+"^1"), source, channel, "origin/dev-source")

  def authorize():
    if channel == "stable":
      verify_stable_history(api, source)
    check_parent(channel, inputs["parent_source"], inputs["base"])
    require(check_source(api, branch, source, trigger) == run_id, "CI changed before publication")

  # Validate before resuming a pre-existing tag too.
  authorize()
  tag = publish.execute(inputs, authorize=authorize)
  require(publish.verify_existing(inputs) == tag, "installed tree or public release diverged")
  note(f"{channel} · verified publication {tag} · source {source} · run {run_id}")


if __name__ == "__main__":
  parser = argparse.ArgumentParser()
  parser.add_argument("channel", choices=CHANNELS)
  parser.add_argument("--verify-promotion", metavar="PREVIOUS")
  args = parser.parse_args()
  if args.verify_promotion:
    require(args.channel == "stable", "unexpected channel for promotion proof")
    verify_promotion(GitHub(), oid(args.verify_promotion), oid("HEAD"))
    raise SystemExit(0)
  trigger = None
  if os.environ["GITHUB_EVENT_NAME"] == "workflow_run":
    trigger = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())["workflow_run"]
  publish_channel(GitHub(), args.channel, trigger)
