"""Reconcile one rolling PR per type using only the protected main-source checkout."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import time

import channel_index
from github_ops import APIError, GitHub, REPO, checked_merge, current_pr, same_pr, trusted
from intake import SOURCE, ancestor as official_ancestor
from patch_stack import ancestor, baselines, git, oid, replay, require
from publish import verify_existing
from prepare_update import candidate, check_workflows, prepare

PREFIX = {"intake": "narupilot-intake-", "index": "narupilot-channels-"}
LEGACY = re.compile(r"Parent [a-f0-9]{40}\. Review vehicle, firmware, safety and control changes before merge\. "
                    r"Evidence https://github.com/narupilot/opendbc/actions/runs/\d+")
AUTOMATION = "AUTOMATION_TOKEN"
MANAGED = "<!-- narupilot/opendbc managed "
WEB = "https://github.com/narupilot/opendbc"


def note(text):
  print(text)
  if os.getenv("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
      print(text+"\n", file=f)


def ensure_contract(dev):
  # The accepted parent can never replace deployment logic or the checks it depends on.
  git("diff", "--exit-code", "--quiet", "HEAD", dev, "--",
      ".github/workflows", "scripts/narupilot", "tests/narupilot")


def parents(commit):
  return git("show", "-s", "--format=%P", commit).decode().strip().split()


def managed_base(pr, base, head):
  # GitHub can retain the old base SHA on a conflicting PR even after the
  # protected ref advances. Only reconciliation may use such an observation.
  reported = pr["base"]["sha"]
  if not same_pr(pr, reported, head):
    return False
  if reported == base:
    return True
  lineage = git("rev-list", "--first-parent", base).decode().splitlines()
  return reported in lineage and parents(head)[0] in lineage


def generated(kind, ref, head, base):
  """Attest every FF link back to the original bot commit. A hand-edited head must never be replaced."""
  anchor = ref.removeprefix(PREFIX[kind])
  require(re.fullmatch("[0-9a-f]{40}", anchor), "invalid managed branch")
  tip = head
  while True:
    ps = parents(tip)
    size = 2 if kind == "intake" else 1
    require(len(ps) in (size, size+1) and ancestor(ps[0], base), "unrelated or modified PR parent")
    prior = ps[-1] if len(ps) > size else None
    if kind == "intake":
      info = baselines(tip)["dev"]
      require(ps[1] == info["base"] and ancestor(ps[1], oid("origin/upstream")), "untrusted proposal pin")
      rebuilt = candidate(ps[0], info, prior)
    else:
      message = git("show", "-s", "--format=%s", tip).decode().strip()
      inputs = message.removeprefix(channel_index.MESSAGE).split()
      require(len(inputs) == 3 and all(re.fullmatch("[0-9a-f]{40}", x) and ancestor(x, y)
                                      for x, y in zip(inputs, channel_index.current())), "invalid index inputs")
      rebuilt = channel_index.build(ps[0], inputs, prior)
    require(tip == rebuilt, "managed PR contains other work; manual review required")
    if not prior:
      require(tip == anchor, "unexpected initial managed commit")
      return ps
    tip = prior


def managed(api, kind, base):
  rows = api.all("pulls?base=dev-source&state=all&sort=created&direction=desc")
  proposals = []
  for row in rows:
    ref = row["head"]["ref"]
    if (not ref.startswith(PREFIX[kind]) or (row["head"].get("repo") or {}).get("full_name") != REPO):
      continue
    proposals.append(row)
    if row["state"] == "open":
      head = row["head"]["sha"]
      require(managed_base(row, base, head) and oid("origin/"+ref) == head, "stale PR checkout")
      generated(kind, ref, head, base)
  opened = sorted((r for r in proposals if r["state"] == "open"), key=lambda r:r["number"], reverse=True)
  return proposals, opened


def current_plan(api, kind, snapshot):
  base = oid("origin/dev-source")
  ensure_contract(base)
  if kind == "intake":
    require(snapshot["dev_sha"] == base, "dev-source moved")
    note(f"Dev {base} · parent {snapshot['source_sha']} · opendbc {snapshot['opendbc_sha']}")
    note("Changes " + json.dumps({k:len(v) for k,v in snapshot["changes"].items()}, sort_keys=True))
    if not snapshot["pending"]:
      require(not snapshot["changed"], "mirror does not match protected Dev")
      return None
  else:
    inputs = channel_index.current()
    if not channel_index.build(base, inputs):
      return None

  history, opened = managed(api, kind, base)
  pr = opened[0] if opened else None
  prior = pr["head"]["sha"] if pr else None
  predecessor = prior
  if prior and parents(prior)[0] == base:
    # Repeating a request must not create an empty commit on top of itself.
    ps = parents(prior)
    if kind == "intake":
      info = baselines(prior)["dev"]
      if (info["base"], info["parent_source"]) == (snapshot["opendbc_sha"], snapshot["source_sha"]):
        predecessor = ps[2] if len(ps) == 3 else None
    elif channel_index.build(base, inputs, ps[1] if len(ps) == 2 else None) == prior:
      predecessor = ps[1] if len(ps) == 2 else None

  if kind == "intake":
    target = prepare(snapshot, predecessor)
    title = "Dev opendbc "+snapshot["opendbc_sha"]
    review = snapshot["safety_review_required"]
    if prior:
      require(official_ancestor(SOURCE, baselines(prior)["dev"]["parent_source"], snapshot["source_sha"]),
              "pending parent would rewind")
  else:
    target = channel_index.build(base, inputs, predecessor)
    title, review = "채널별 패치 선택과 라이브러리 배포 기록 동기화", False

  ref = pr["head"]["ref"] if pr else PREFIX[kind]+target
  if not pr and any(r["head"]["ref"] == ref or r["head"]["sha"] == target or
                    (not r.get("merged_at") and api.api("git/commits/"+r["head"]["sha"])["tree"]["sha"] ==
                     git("rev-parse", target+"^{tree}").decode().strip()) for r in history):
    note("Closed proposal retained; no duplicate PR.")
    return None
  state, run = "awaiting CI", None
  if prior == target:
    bound = current_pr(api, pr, base, target)
    if bound:
      state, run = api.ci(target, pr=bound)
    else:
      state = "stale CI base/head"
  elif prior:
    require(ancestor(prior, target), "non-fast-forward proposal")
  note(f"{kind} {target} · CI {state} · independent review {review}")
  if run:
    note(f"[Run {run}]({WEB}/actions/runs/{run})")
  if state in ("failure", "cancelled", "timed_out", "action_required"):
    note("Blocked by CI. Only documented hosted-runner allocation failures are retried automatically.")
    if run:
      jobs = api.all(f"actions/runs/{run}/jobs?filter=latest", "jobs")
      for job in jobs:
        if job["conclusion"] not in ("success", "skipped"):
          note(f"- [{job['name']}]({WEB}/actions/runs/{run}/job/{job['id']}) · {job['conclusion']}")
  return dict(kind=kind, base=base, ref=ref, head=target, prior=prior, title=title, review=review,
              pr=pr["number"] if pr else None, superseded=[p["number"] for p in opened[1:]],
              run=run, state=state, snapshot=snapshot if kind == "intake" else list(inputs))


def body(plan):
  lines = [MANAGED+plan["kind"]+" -->", "", f"Dev 기준 {plan['base']}", f"후보 {plan['head']}"]
  if plan["kind"] == "intake":
    snapshot = plan["snapshot"]
    lines.extend([f"본체 원본 {snapshot['source_sha']}", f"opendbc {snapshot['opendbc_sha']}",
                  "", " · ".join(f"{k} {len(v)}건" for k,v in sorted(snapshot["changes"].items())) or "본체 참조만 변경"])
    if plan["review"]:
      lines.append("차량·안전·운영 영향 독립 검토 대상입니다. 현재 후보의 필수 검사와 별도 승인이 필요합니다.")
  else:
    lines.append("보호 소스의 선택과 라이브러리 배포 기록만 동기화합니다.")
  lines.extend(["", f"CI {plan['state']}"])
  if plan["run"]:
    lines.append(f"[검증 기록]({WEB}/actions/runs/{plan['run']})")
    if plan["state"] != "success":
      lines.append("검사 통과 전 병합과 게시를 차단합니다.")
  lines.append("<!-- /managed -->")
  return "\n\n".join(lines)


def current_proposal(api, pr, plan, owner):
  # After an atomic push the PR and ref APIs may still report the verified
  # predecessor. Only the exact new head on both surfaces permits a write.
  base, head, ref = plan["base"], plan["head"], plan["ref"]
  reported = pr["head"]["sha"]
  known = {head, plan["prior"] or head}
  require(pr["user"]["login"] == owner and (not plan["pr"] or pr["number"] == plan["pr"]) and
          pr["head"]["ref"] == ref and reported in known and managed_base(pr, base, reported) and
          parents(head)[0] == base and api.tip("dev-source") == base, "unrelated PR or protected base changed")
  try:
    remote = api.tip(ref)
  except APIError as err:
    if err.status == 404 and not plan["pr"]:
      return False  # The newly created ref is not visible yet. Never repeat POST here.
    raise
  require(remote in known, "unrelated commit on proposed ref")
  return reported == remote == head


def open_or_update(api, plan, owner):
  ref, head = plan["ref"], plan["head"]
  if not plan["pr"]:
    try:
      pr = api.api("pulls", "POST", dict(title=plan["title"], base="dev-source", head=ref, body=body(plan),
                                          draft=plan["review"]), credential=AUTOMATION)
    except APIError as err:
      if err.status not in (0, 422, 500, 502, 503, 504):
        raise
      # A timeout or duplicate response may have created the PR.
      matches = api.all("pulls?state=all&base=dev-source&head=narupilot:"+ref)
      require(len(matches) == 1, "proposal creation could not be reconciled")
      pr = matches[0]
  else:
    pr = api.api("pulls/"+str(plan["pr"]))
  number = pr["number"]
  for delay in (0, 2, 5, 10):
    if delay:
      note(f"PR #{number} and ref not yet synchronized; checking again in {delay}s")
      time.sleep(delay)
      pr = api.api("pulls/"+str(number))
      require(pr["number"] == number, "unrelated PR after retry")
    if current_proposal(api, pr, plan, owner):
      break
  else:
    raise ValueError("pushed head not visible on both PR and ref; next intake will reconcile")
  old = pr.get("body") or ""
  if old.startswith(MANAGED) and "<!-- /managed -->" in old:
    contents = body(plan)+old.split("<!-- /managed -->", 1)[1]
  elif LEGACY.fullmatch(old):
    contents = body(plan)
  else:
    raise ValueError("manual edit to proposal header; leaving it untouched")
  if (pr["title"], old) != (plan["title"], contents):
    api.api(f"pulls/{pr['number']}", "PATCH", {"title":plan["title"], "body":contents}, credential=AUTOMATION)
  note(f"[PR #{pr['number']}]({WEB}/pull/{pr['number']}) · {head}")
  return pr


def retire(api, plan, pr, owner):
  # Retire only proven superseded, untouched automation drafts. Never delete history or a user's branch.
  for number in plan["superseded"]:
    old = api.api(f"pulls/{number}")
    ref, rev = old["head"]["ref"], old["head"]["sha"]
    if not (plan["kind"] == "intake" and old["user"]["login"] == owner and old["draft"] and
            ref == PREFIX["intake"]+rev and managed_base(old, plan["base"], rev) and LEGACY.fullmatch(old["body"] or "")
            and old["comments"] == old["review_comments"] == 0 and not api.all(f"pulls/{number}/reviews")):
      note(f"PR #{number} preserved for manual review")
      continue
    require(oid("origin/"+ref) == rev and api.tip(ref) == rev and api.tip(plan["ref"]) == plan["head"],
            "superseded PR moved")
    info = baselines(rev)["dev"]
    require(ancestor(info["base"], plan["snapshot"]["opendbc_sha"]) and
            official_ancestor(SOURCE, info["parent_source"], plan["snapshot"]["source_sha"]),
            "superseded PR is not an ancestor")
    current = api.api(f"pulls/{pr['number']}")
    require(current_proposal(api, current, plan, owner), "replacement changed")
    api.api(f"pulls/{number}", "PATCH", dict(state="closed", body=old["body"]+f"\n\n후속 후보 #{pr['number']}"),
            credential=AUTOMATION)
    note(f"Superseded generated draft #{number} → #{pr['number']}")


def live(api, plan):
  trusted(api)
  require(api.tip("dev-source") == plan["base"] == oid("origin/dev-source"), "source changed")
  if plan["kind"] == "intake":
    snapshot = plan["snapshot"]
    require(api.tip("upstream") == snapshot["mirror_sha"], "mirror changed")
    check_workflows(snapshot, plan["head"])
  else:
    require(plan["snapshot"] == [api.tip(x) for x in ("main-source", "dev", "main")], "index inputs moved")


def apply(api, plan):
  live(api, plan)
  require(os.environ.get(AUTOMATION), "missing scoped credential")
  env = {k:v for k,v in os.environ.items() if k != AUTOMATION}
  env["GH_TOKEN"] = os.environ[AUTOMATION]
  owner = subprocess.check_output(["gh", "api", "user", "--jq", ".login"], env=env, text=True).strip()
  if plan["pr"]:
    prev = api.api("pulls/"+str(plan["pr"]))
    text = prev.get("body") or ""
    require(LEGACY.fullmatch(text) or (text.startswith(MANAGED) and "<!-- /managed -->" in text),
            "manual proposal header change; not updating branch")
    require(prev["user"]["login"] == owner and managed_base(prev, plan["base"], plan["prior"]) and
            prev["head"]["ref"] == plan["ref"] and api.tip(plan["ref"]) == plan["prior"],
            "not a current automation PR")
  if plan["prior"] != plan["head"]:
    if not plan["prior"]:
      ref = "refs/heads/"+plan["ref"]
      remote = git("ls-remote", "--heads", "origin", ref).decode().split()
      require(not remote or remote == [plan["head"], ref], "unrelated work on proposed ref")
    require(git("remote", "get-url", "--push", "origin").decode().strip() in
            (WEB, WEB+".git"), "unexpected origin")
    refs = [plan["head"]+":refs/heads/"+plan["ref"]]
    if plan["kind"] == "intake":
      refs.append(plan["snapshot"]["opendbc_sha"]+":refs/heads/upstream")
    # A crash after push can be resumed with exactly the same commit. Never force a ref.
    subprocess.run(["git", "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
                    "push", "--atomic", "origin", *refs], env=env, check=True)
  pr = open_or_update(api, plan, owner)
  retire(api, plan, pr, owner)


def check_published(base):
  # A docs-only GITHUB_TOKEN merge does not produce a source push run. Keep the
  # last successful source available to the publisher until it is fully deployed.
  require(verify_existing(dict(channel="dev", **replay(base, "dev"))), "finish current Dev publication first")


def authorize(api, plan, pr):
  live(api, plan)
  require(pr["head"]["ref"] == plan["ref"] and plan["head"] == plan["prior"] and
          ancestor(plan["base"], plan["head"]), "not the verified proposal")
  if plan["kind"] == "intake":
    require(not plan["snapshot"]["changed"], "mirror not accepted")
    current = json.loads(subprocess.check_output(["bash","scripts/narupilot/verify_parent.sh"]))
    require(current == plan["snapshot"], "parent, mirror, hold or review scope changed")
    if plan["review"]:
      require(api.approved(pr), "missing independent review for current head")
  else:
    check_published(plan["base"])


def merge(api, plan):
  pr = api.api("pulls/"+str(plan["pr"]))
  if pr["draft"] or (plan["review"] and not api.approved(pr)):
    note(f"PR #{plan['pr']} awaits readiness or independent review of {plan['head']}")
    return
  checked_merge(api, plan["pr"], plan["base"], plan["head"], lambda p:authorize(api, plan, p),
                credential=AUTOMATION if plan["kind"] == "intake" else None)


def main():
  parser = argparse.ArgumentParser()
  parser.add_argument("action", choices=["plan", "apply", "merge"])
  parser.add_argument("--kind", choices=PREFIX, default="intake")
  args = parser.parse_args()
  api = GitHub()
  path = Path("proposal.json")
  if args.action == "plan":
    snapshot = json.loads(Path("accepted.json").read_bytes()) if args.kind == "intake" else None
    plan = current_plan(api, args.kind, snapshot)
    path.write_text(json.dumps(plan, sort_keys=True, indent=2)+"\n")
    if not plan:
      if args.kind == "intake" and not snapshot["pending"] and os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
          print("nochange=true", file=f)
      note(f"{args.kind} · no update")
      return
    if os.getenv("GITHUB_OUTPUT"):
      with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        print("propose=true", file=f)
        if plan["state"] == "success":
          print("merge=true", file=f)
  else:
    plan = json.loads(path.read_bytes())
    require(plan["kind"] == args.kind, "wrong plan type")
    (apply if args.action == "apply" else merge)(api, plan)


if __name__ == "__main__":
  main()
