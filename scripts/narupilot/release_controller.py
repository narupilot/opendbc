"""Reconcile a protected source with its release, never deriving publication authority from a draft."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from github_ops import GitHub, REPO, WORKFLOW, WORKFLOW_PATH, trusted
from intake import PARENT, pin_at, run
from patch_stack import CHANNELS, oid, replay, require, validate_changes
from pipeline import ensure_contract, note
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
  previous = oid(source+"^1")
  validate_changes(previous, source, channel, "origin/dev-source")

  def authorize():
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
  args = parser.parse_args()
  trigger = None
  if os.environ["GITHUB_EVENT_NAME"] == "workflow_run":
    trigger = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())["workflow_run"]
  publish_channel(GitHub(), args.channel, trigger)
