"""GitHub evidence for the protected opendbc source branches. Never runs PR code."""
import json
import os
import re
import subprocess
import time

from ci_recovery import GATE, REPO, WORKFLOW, WORKFLOW_PATH, checkout_proved
from patch_stack import git, oid, require

PREFIX = f"repos/{REPO}/"
CHECKS = {"verify", GATE, "suite (mac, macos-latest)", "suite (mutation, macos-latest)"}
CHECKS |= {f"suite ({s}, ubuntu-24.04)" for s in ("regular", "linux", "safety", "mutation", "models0", "models1", "models2", "models3")}


class APIError(RuntimeError):
  def __init__(self, status, endpoint):
    self.status = status
    super().__init__(f"GitHub HTTP {status} on {endpoint}")


class GitHub:
  def api(self, endpoint, method="GET", data=None, *, pages=False, credential=None):
    cmd = ["gh", "api", "-X", method, PREFIX+endpoint]
    if pages:
      cmd.extend(("--paginate", "--slurp"))
    if data is not None:
      cmd.extend(("--input", "-"))
    env = {k:v for k,v in os.environ.items() if k != "AUTOMATION_TOKEN"}
    if credential:
      env["GH_TOKEN"] = os.environ[credential]
      require(bool(env["GH_TOKEN"]), "missing scoped credential")
    for delay in (0, 2, 5):
      if delay:
        time.sleep(delay)
      try:
        p = subprocess.run(cmd, env=env, input=json.dumps(data) if data is not None else None,
                           text=True, capture_output=True, timeout=90)
        if not p.returncode:
          return json.loads(p.stdout) if p.stdout.strip() else {}
        code = re.search(r"HTTP (\d{3})", p.stderr)
        status = int(code[1]) if code else 0
      except subprocess.TimeoutExpired:
        status = 0
      # Writes are reconciled by their caller, never retried blindly.
      if method != "GET" or status not in (0, 429, 500, 502, 503, 504):
        break
    raise APIError(status, endpoint)

  def all(self, path, key=None):
    pages = self.api(path+("&" if "?" in path else "?")+"per_page=100", pages=True)
    rows = []
    for page in pages:
      items = page[key] if key else page
      require(isinstance(items, list), "invalid paginated response")
      rows.extend(items)
    if key and pages:
      require(len(rows) == pages[0]["total_count"], "truncated or changing GitHub list")
    return rows

  def tip(self, branch):
    commit = self.api("git/ref/heads/"+branch)["object"]
    require(commit["type"] == "commit" and re.fullmatch("[0-9a-f]{40}", commit["sha"]), "invalid branch")
    return commit["sha"]

  def permission(self, user):
    require(re.fullmatch("[a-zA-Z0-9-]+", user), "invalid reviewer")
    return self.api(f"collaborators/{user}/permission")["permission"]

  def approved(self, pr, *, required=True, admin=False):
    """Ignore stale approvals. Outstanding change requests always block."""
    latest = {}
    for review in self.all(f"pulls/{pr['number']}/reviews"):
      if review["state"] in ("APPROVED", "DISMISSED", "CHANGES_REQUESTED"):
        latest[review["user"]["login"].lower()] = review
    if any(r["state"] == "CHANGES_REQUESTED" for r in latest.values()):
      return False
    allowed = ("admin",) if admin else ("admin", "write")
    return not required or any(r["state"] == "APPROVED" and r["commit_id"] == pr["head"]["sha"] and
               u != pr["user"]["login"].lower() and r["user"]["type"] == "User" and
               self.permission(u) in allowed
               for u, r in latest.items())

  def ci(self, head, *, pr=None, branch=None):
    """Only the latest matching run, with the exact required matrix and gate, can authorize a write."""
    require(re.fullmatch("[0-9a-f]{40}", head), "invalid CI SHA")
    rows = self.all(f"actions/workflows/{WORKFLOW}/runs?head_sha={head}", "workflow_runs")
    for run in sorted(rows, key=lambda r: r["id"], reverse=True):
      if pr:
        if run["event"] != "pull_request" or run["head_branch"] != pr["head"]["ref"]:
          continue
        refs = run["pull_requests"]
        if len(refs) != 1 or refs[0]["number"] != pr["number"]:
          return "ambiguous PR association", run["id"]
        if any(refs[0][side][key] != pr[side][key] for side in ("base", "head") for key in ("sha", "ref")):
          return "stale CI base/head", run["id"]
      elif run["event"] not in ("push", "workflow_dispatch") or run["head_branch"] != branch:
        continue
      require(run["repository"]["full_name"] == run["head_repository"]["full_name"] == REPO and
              run["workflow_id"] == WORKFLOW and run["path"] == WORKFLOW_PATH and run["head_sha"] == head,
              "untrusted CI identity")
      run_id = run["id"]
      if run["status"] != "completed" or run["conclusion"] != "success":
        return run["conclusion"] or run["status"], run_id
      jobs = self.all(f"actions/runs/{run_id}/jobs?filter=latest", "jobs")
      require(len(jobs) == len(CHECKS) and {j["name"] for j in jobs} == CHECKS and
              all(j["run_id"] == run_id and j["head_sha"] == head and j["conclusion"] == "success"
                  and j["steps"] and j["runner_name"] for j in jobs), "missing or failed required CI jobs")
      if pr and pr.get("tested_merge"):
        # The PR API may keep its opening base indefinitely. A prior success
        # must not be interpreted as testing a newer target branch.
        if any(not checkout_proved(j, pr["tested_merge"]) for j in jobs if j["name"] != GATE):
          return "stale CI base/head", run_id
      return "success", run_id
    return "awaiting CI", None


def trusted(api):
  require(os.environ["GITHUB_REPOSITORY"] == REPO and os.environ["GITHUB_REF"] == "refs/heads/main-source" and
          os.environ["GITHUB_SHA"] == oid("HEAD") == api.tip("main-source"), "stale or untrusted controller")


def same_pr(pr, base, head, *, ready=False):
  return (pr["state"] == "open" and (not ready or not pr["draft"]) and
          pr["head"]["repo"]["full_name"] == pr["base"]["repo"]["full_name"] == REPO and
          pr["head"]["sha"] == head and pr["base"]["sha"] == base and pr["base"]["ref"] == "dev-source")


def current_pr(api, pr, base, head, *, ready=False):
  """Bind a rolling PR to its real test merge. Never rewrite the REST or Actions snapshot."""
  if same_pr(pr, base, head, ready=ready):
    return pr
  recorded = pr["base"]["sha"]
  merge = pr.get("merge_commit_sha")
  if (not same_pr(pr, recorded, head, ready=ready) or not re.fullmatch("[0-9a-f]{40}", merge or "") or
      recorded not in git("rev-list", "--first-parent", base).decode().splitlines() or api.tip("dev-source") != base):
    return None
  # A server-generated test merge must have both exact parents, and its tree
  # must be the reviewed candidate. All CI checkouts must also attest this SHA.
  commit = api.api("git/commits/"+merge)
  if ([p["sha"] for p in commit["parents"]] != [base, head] or
      commit["tree"]["sha"] != git("rev-parse", head+"^{tree}").decode().strip()):
    return None
  return dict(pr, tested_merge=merge, tested_base=base)


def checked_merge(api, number, base, head, authorize, *, credential=None):
  """Use normal merge only. Recheck inputs on retries, including an ambiguous API response."""
  path = f"pulls/{number}"
  for delay in (0, 2, 5, 10):
    if delay:
      time.sleep(delay)
    pr = api.api(path)
    if pr.get("merged"):
      return verify_merge(api, pr["merge_commit_sha"], base, head)
    pr = current_pr(api, pr, base, head, ready=True)
    require(pr, "PR changed or paused; next intake will reconcile")
    if pr.get("mergeable") is False or pr.get("mergeable_state") in ("dirty", "behind"):
      raise ValueError("PR conflict or stale base; regenerate only the managed candidate on next intake")
    trusted(api)
    status, run_id = api.ci(head, pr=pr)
    require(status == "success", f"CI {run_id} is {status}")
    require(api.approved(pr, required=False), "unresolved change request")
    authorize(pr)
    require(api.tip("dev-source") == base and api.tip("main-source") == oid("HEAD"), "protected source changed")
    try:
      result = api.api(path+"/merge", "PUT", dict(sha=head, merge_method="merge"), credential=credential)
    except APIError as err:
      if err.status not in (0, 405, 409, 429, 500, 502, 503, 504):
        raise
      print(f"::warning::PR #{number} merge HTTP {err.status}, state {pr.get('mergeable_state')}, rechecking")
      continue
    require(result.get("merged") is True, "merge rejected")
    return verify_merge(api, result["sha"], base, head)
  current = api.api(path)
  require(current.get("merged"), f"PR #{number} merge still blocked, will reconcile on next intake")
  return verify_merge(api, current["merge_commit_sha"], base, head)


def verify_merge(api, sha, base, head):
  commit = api.api("git/commits/"+sha)
  require([p["sha"] for p in commit["parents"]] == [base, head] and
          commit["tree"]["sha"] == git("rev-parse", head+"^{tree}").decode().strip(),
          "unexpected protected merge parents or tree")
  print(f"Verified merge {sha}")
  return sha
