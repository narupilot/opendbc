"""Merge eligible same-repository development PRs after review, never a trusted workflow change."""
import json
import os
from pathlib import Path

from github_ops import GitHub, REPO, WORKFLOW, checked_merge, current_pr, trusted
from patch_stack import ROOT, ancestor, files, oid, replay, require, validate_changes
from pipeline import AUTOMATION, check_published, ensure_contract, note
from release_controller import check_parent

DOCS = {"ROADMAP.md", "docs/migration.md"}


def kind(base, head):
  old, new = files(base), files(head)
  paths = {p for p in set(old) | set(new) if old.get(p) != new.get(p)}
  if not paths or not ancestor(base, head):
    return None
  if paths <= DOCS and all(old.get(p, b"").startswith(b"100644 blob ") and
                           new.get(p, b"").startswith(b"100644 blob ") for p in paths):
    return "documentation"
  allowed = {ROOT+"dev.series", ROOT+"catalog.json", "docs/patches/README.md"}
  if (paths & {ROOT+"catalog.json", ROOT+"dev.series"} and
      all(p in allowed or p.startswith((ROOT+"versions/", "opendbc/", "examples/")) for p in paths)):
    return "product"
  return None


def authorize(api, pr, category):
  base, head = pr.get("tested_base", pr["base"]["sha"]), pr["head"]["sha"]
  require(pr["head"]["ref"].startswith("codex/") and api.permission(pr["user"]["login"]) in ("admin", "write"),
          "untrusted contributor")
  require(kind(base, head) == category, "ineligible change")
  ensure_contract(head)
  validate_changes(base, head, "dev", base)
  record = replay(head, "dev")
  if category == "product":
    require(api.approved(pr), "missing independent review for this product")
    check_parent("dev", record["parent_source"], record["base"])
  else:
    check_published(base)


def reconcile(api, mode):
  trusted(api)
  run = None
  if os.environ["GITHUB_EVENT_NAME"] == "workflow_run":
    run = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())["workflow_run"]
    require(run["workflow_id"] == WORKFLOW and run["event"] == "pull_request" and
            run["head_repository"]["full_name"] == REPO and run["conclusion"] == "success", "invalid trigger")
    if len(run["pull_requests"]) != 1:
      return
    rows = [api.api(f"pulls/{int(run['pull_requests'][0]['number'])}")]
  else:
    rows = api.all("pulls?state=open&base=dev-source")

  base = oid("origin/dev-source")
  for pr in rows:
    head, number = pr["head"]["sha"], pr["number"]
    if ((pr["head"].get("repo") or {}).get("full_name") != REPO or not pr["head"]["ref"].startswith("codex/")
        or (run and head != run["head_sha"])):
      continue
    pr = current_pr(api, pr, base, head, ready=True)
    if not pr:
      continue
    category = kind(base, head)
    if not category or (mode != "inspect" and category != mode):
      continue
    state, current = api.ci(head, pr=pr)
    if state != "success" or (run and current != run["id"]):
      note(f"PR #{number} waits for CI {current} on the current base and head")
      continue
    if category == "product" and not api.approved(pr):
      note(f"PR #{number} awaits independent product review")
      continue
    authorize(api, pr, category)
    if mode == "inspect":
      with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        print(f"{category}=true", file=f)
      continue
    checked_merge(api, number, base, head, lambda p:authorize(api, p, category),
                  credential=AUTOMATION if mode == "product" else None)
    break  # The base moved. No other PR can still have this base.


if __name__ == "__main__":
  reconcile(GitHub(), os.environ["MODE"])
