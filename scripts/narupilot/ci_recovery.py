"""러너 미배정으로 실패한 현재 PR의 차량 CI만 제한적으로 재실행한다."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

REPO = "narupilot/opendbc"
WORKFLOW = 460171504
WORKFLOW_PATH = ".github/workflows/narupilot-ci.yml"
GATE = "Vehicle, safety and patch verification"
MISSING_RUNNER = "The job was not acquired by Runner of type hosted even after multiple attempts"
MAX_ATTEMPTS = 3
SOURCE_BRANCHES = ("dev-source", "main-source")
SHA = re.compile(r"[0-9a-f]{40}")
SUITE = re.compile(r"suite \((regular|safety|mutation|linux|models[0-3]|mac), (ubuntu-24\.04|macos-latest)\)")


class Blocked(Exception):
  """증거가 충분하지 않아 재실행하지 않는다."""


def require(condition, reason):
  if not condition:
    raise Blocked(reason)


def number(value):
  require(type(value) is int and value > 0, "invalid numeric identifier")
  return value


class GitHub:
  def request(self, path, method="GET"):
    # 경로는 고정 저장소와 검증된 숫자 또는 SHA로만 구성한다.
    result = subprocess.run(["gh", "api", "--method", method, f"repos/{REPO}/{path}"],
                            capture_output=True, text=True, check=False, timeout=60)
    if result.returncode:
      raise RuntimeError("GitHub API request failed")
    return json.loads(result.stdout) if result.stdout.strip() else {}

  def pages(self, path, field=None):
    result = []
    for page in range(1, 21):
      sep = "&" if "?" in path else "?"
      data = self.request(f"{path}{sep}per_page=100&page={page}")
      items = data[field] if field else data
      require(isinstance(items, list), "invalid API list")
      result.extend(items)
      if len(items) < 100:
        return result
    raise Blocked("API pagination limit")


def trusted(api, sha, env):
  require(env.get("GITHUB_REPOSITORY") == REPO and env.get("GITHUB_REF") == "refs/heads/main-source"
          and env.get("GITHUB_EVENT_NAME") == "workflow_run" and SHA.fullmatch(sha), "untrusted context")
  local = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
  require(local == sha, "checkout differs from trusted SHA")
  branch = api.request("branches/main-source")
  require(branch["commit"]["sha"] == sha, "main-source changed")


def check_run(api, event, trusted_sha):
  require(event.get("action") == "completed" and event["repository"]["full_name"] == REPO, "wrong event")
  trigger = event["workflow_run"]
  run_id = number(trigger["id"])
  attempt = number(trigger["run_attempt"])
  require(attempt < MAX_ATTEMPTS, "attempt limit reached")
  require(trigger["workflow_id"] == WORKFLOW and trigger["event"] in ("pull_request", "push", "workflow_dispatch")
          and trigger["status"] == "completed" and trigger["conclusion"] == "failure", "wrong triggering run")
  workflow = api.request(f"actions/workflows/{WORKFLOW}")
  require(workflow["id"] == WORKFLOW and workflow["path"] == WORKFLOW_PATH
          and workflow["state"] == "active", "unexpected workflow")
  run = api.request(f"actions/runs/{run_id}")
  require(run["id"] == run_id and run["workflow_id"] == WORKFLOW and run["path"] == WORKFLOW_PATH
          and run["event"] == trigger["event"] and run["status"] == "completed"
          and run["conclusion"] == "failure" and run["run_attempt"] == attempt
          and run["head_sha"] == trigger["head_sha"] and SHA.fullmatch(run["head_sha"])
          and run["repository"]["full_name"] == REPO and run["head_repository"]["full_name"] == REPO,
          "run changed or untrusted")
  if run["event"] == "pull_request":
    prs = run["pull_requests"]
    require(len(prs) == 1, "ambiguous PR association")
    pr_ref = prs[0]
    pr_number = number(pr_ref["number"])
    require(len(trigger["pull_requests"]) == 1 and trigger["pull_requests"][0]["number"] == pr_number,
            "event PR differs")
    pr = api.request(f"pulls/{pr_number}")
    require(pr["state"] == "open" and pr["head"]["repo"]["full_name"] == REPO
            and pr["base"]["repo"]["full_name"] == REPO and pr["base"]["ref"] in SOURCE_BRANCHES
            and pr["head"]["sha"] == run["head_sha"] == pr_ref["head"]["sha"]
            and pr["base"]["sha"] == pr_ref["base"]["sha"]
            and pr["base"]["ref"] == pr_ref["base"]["ref"]
            and pr["head"]["ref"] == pr_ref["head"]["ref"], "PR changed or closed")
    live = api.request("branches/"+pr["base"]["ref"])["commit"]["sha"]
    if live != pr["base"]["sha"]:
      merge = pr.get("merge_commit_sha")
      require(SHA.fullmatch(merge or ""), "no current test merge")
      record = api.request("git/commits/"+merge)
      require([item["sha"] for item in record["parents"]] == [live, run["head_sha"]] and
              record["tree"]["sha"] == api.request("git/commits/"+run["head_sha"])["tree"]["sha"],
              "protected base or PR test merge changed")
      run["tested_merge"] = merge
    refs = (trusted_sha, live, pr["head"]["sha"])
    runs = api.pages(f"actions/workflows/{WORKFLOW}/runs?event=pull_request&head_sha={run['head_sha']}", "workflow_runs")
    for other in runs:
      require(other["workflow_id"] == WORKFLOW and other["path"] == WORKFLOW_PATH, "unexpected workflow history")
      if other["id"] > run_id:
        require(other["pull_requests"] and all(p["number"] != pr_number for p in other["pull_requests"]),
                "newer or ambiguous CI exists")
  else:
    branch = run["head_branch"]
    require(branch in SOURCE_BRANCHES and trigger["head_branch"] == branch and not run["pull_requests"],
            "unprotected source branch")
    require(api.request(f"branches/{branch}")["commit"]["sha"] == run["head_sha"], "source branch changed")
    refs = (trusted_sha, run["head_sha"])
    runs = api.pages(f"actions/workflows/{WORKFLOW}/runs?branch={branch}", "workflow_runs")
    for other in runs:
      require(other["workflow_id"] == WORKFLOW and other["path"] == WORKFLOW_PATH, "unexpected workflow history")
      require(not (other["id"] > run_id and other["event"] in ("push", "workflow_dispatch")
                   and other["head_branch"] == branch), "newer source CI exists")
  # PR이 CI 정의 자체를 바꾸었거나 신뢰된 정의와 다른 경우 자동 복구하지 않는다.
  blobs = []
  for ref in refs:
    require(SHA.fullmatch(ref), "invalid workflow ref")
    content = api.request(f"contents/{WORKFLOW_PATH}?ref={ref}")
    require(content["type"] == "file" and SHA.fullmatch(content["sha"]), "invalid workflow file")
    blobs.append(content["sha"])
  require(len(set(blobs)) == 1, "CI workflow differs from trusted definition")
  require(any(r["id"] == run_id for r in runs), "run missing from workflow history")
  return run


def unassigned(api, job, run):
  if not (job.get("runner_name") in ("", None) and job.get("runner_id") in (0, None)
          and job.get("steps") == [] and job.get("labels") in (["ubuntu-24.04"], ["macos-latest"])):
    return False
  url = job.get("check_run_url", "")
  match = re.fullmatch(r"https://api\.github\.com/repos/narupilot/opendbc/check-runs/([0-9]+)", url)
  if not match:
    return False
  check_id = int(match.group(1))
  check = api.request(f"check-runs/{check_id}")
  if not (check["id"] == check_id and check["name"] == job["name"]
          and check["status"] == "completed" and check["conclusion"] == job["conclusion"]
          and check["head_sha"] == run["head_sha"]
          and check["check_suite"]["id"] == run["check_suite_id"]):
    return False
  annotations = api.pages(f"check-runs/{check_id}/annotations")
  return any(a.get("annotation_level") == "failure" and
             (a.get("message") or "").splitlines()[:1] == [MISSING_RUNNER] for a in annotations)


def checkout_proved(job, merge):
  label = "Verify PR checkout " + merge
  return [s["conclusion"] for s in job["steps"] if s.get("name") == label] == ["success"]


def inspect_attempt(api, run, attempt):
  jobs = api.pages(f"actions/runs/{number(run['id'])}/attempts/{number(attempt)}/jobs", "jobs")
  require(jobs, "no job evidence")
  missing = []
  cancelled = []
  gates = []
  skipped = []
  names = set()
  for job in jobs:
    require(job["run_id"] == run["id"] and job.get("run_attempt", attempt) == attempt
            and job["head_sha"] == run["head_sha"] and job["status"] == "completed", "job identity mismatch")
    name = job["name"]
    require(name in ("verify", GATE) or SUITE.fullmatch(name), "unexpected CI job")
    require(name not in names, "duplicate CI job")
    names.add(name)
    conclusion = job["conclusion"]
    if name == GATE:
      gates.append(job)
      if conclusion == "failure":
        # 게이트 실패는 실제 검증 실패의 부수 결과일 수 있다.
        continue
      if conclusion == "cancelled":
        require(unassigned(api, job, run), "gate cancelled without runner evidence")
        missing.append(name)
        cancelled.append(name)
        continue
    if conclusion == "success":
      require(job.get("runner_name") and job.get("steps"), "successful job lacks execution evidence")
      if run.get("tested_merge") and name != GATE:
        require(checkout_proved(job, run["tested_merge"]), "CI checkout differs from current test merge")
    elif conclusion in ("failure", "cancelled"):
      require(unassigned(api, job, run), "real or unverified job failure")
      missing.append(name)
      if conclusion == "cancelled":
        cancelled.append(name)
    elif conclusion == "skipped":
      skipped.append(name)
    else:
      raise Blocked("cancelled or incomplete job")
  require(len(gates) <= 1, "duplicate gate")
  if run.get("tested_merge") and attempt == 1:
    require(any(j["name"] == "verify" and j["conclusion"] == "success" for j in jobs), "missing test merge proof")
  if missing:
    require(len(gates) == 1 and gates[0]["conclusion"] in ("failure", "cancelled"), "failed gate evidence missing")
    require(not skipped or "verify" in missing and all(SUITE.fullmatch(n) for n in skipped),
            "unexplained skipped jobs")
  else:
    require(not skipped and all(g["conclusion"] == "success" for g in gates), "unexplained failure or skip")
  return missing, cancelled


def recover(api, event, sha, env):
  trusted(api, sha, env)
  run = check_run(api, event, sha)
  # 수동 재실행도 이전 시도에 실제 실패가 있으면 자동 재시도하지 않는다.
  for attempt in range(1, run["run_attempt"] + 1):
    missing, cancelled = inspect_attempt(api, run, attempt)
  require(missing, "no missing verification in current attempt")
  # 재실행 직전에 PR, 최신 CI, 신뢰된 브랜치가 여전히 같은지 재확인한다.
  trusted(api, sha, env)
  current = check_run(api, event, sha)
  require(current["id"] == run["id"] and current["run_attempt"] == run["run_attempt"] and
          current.get("tested_merge") == run.get("tested_merge"), "run changed")
  # 취소된 미배정 작업은 failed-jobs에 포함되지 않을 수 있어 전체 재실행한다.
  endpoint = "rerun" if cancelled else "rerun-failed-jobs"
  api.request(f"actions/runs/{number(run['id'])}/{endpoint}", "POST")
  return run["id"], run["run_attempt"] + 1, len(missing)


def main():
  try:
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
    run, attempt, count = recover(GitHub(), event, os.environ["GITHUB_SHA"], os.environ)
    print(f"CI recovery requested for run {run}, attempt {attempt}, missing jobs {count}")
    return 0
  except Blocked as exc:
    print(f"CI recovery skipped: {exc}")
    return 0
  except (KeyError, TypeError, ValueError, OSError, RuntimeError, subprocess.SubprocessError):
    print("CI recovery stopped: evidence or API unavailable", file=sys.stderr)
    return 1


if __name__ == "__main__":
  sys.exit(main())
