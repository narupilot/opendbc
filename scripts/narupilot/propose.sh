#!/usr/bin/env bash
# No candidate checkout. The main-source job has already replayed the snapshot.
set -euo pipefail
test "$GITHUB_REPOSITORY" = narupilot/opendbc
test "$GITHUB_REF" = refs/heads/main-source
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
test -f candidate.bundle
test -n "${GH_TOKEN:?Missing scoped narupilot-automation credential}"
pin=$(jq -er .opendbc_sha accepted.json)
source=$(jq -er .source_sha accepted.json)
old=$(git rev-parse origin/dev-source)
candidate=$(git rev-parse refs/heads/candidate)
test "$(git show -s --format=%P "$candidate")" = "$old $pin"
branch="narupilot-intake-$candidate"
remote() { git ls-remote --heads origin "refs/heads/$1" | cut -f1; }
case "$(git remote get-url --push origin)" in https://github.com/narupilot/opendbc|https://github.com/narupilot/opendbc.git) ;; *) exit 1 ;; esac
test "$(remote main-source)" = "$GITHUB_SHA"
test "$(remote dev-source)" = "$old"
test "$(remote upstream)" = "$(jq -er .mirror_sha accepted.json)"
git merge-base --is-ancestor origin/upstream "$pin"
existing=$(remote "$branch")
if [[ -n "$existing" && "$existing" != "$candidate" ]]; then exit 1; fi
# Recheck the exact reviewed inventory and the unchanged executable workflow tree.
python3 scripts/narupilot/prepare_update.py accepted.json --check-candidate "$candidate"
git -c credential.helper= -c 'credential.helper=!gh auth git-credential' push --atomic origin \
  "$pin:refs/heads/upstream" "$candidate:refs/heads/$branch"
if [[ $(gh pr list --base dev-source --head "$branch" --state all --json number --jq length) == 0 ]]; then
  gh pr create --draft --base dev-source --head "$branch" --title "Dev opendbc $pin" \
    --body "Parent $source. Review vehicle, firmware, safety and control changes before merge. Evidence $GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"
fi
