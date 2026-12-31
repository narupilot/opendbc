#!/usr/bin/env bash
set -euo pipefail
parent=$(mktemp -d)
trap 'rm -rf "$parent"' EXIT
git clone --quiet --filter=blob:none --no-checkout --single-branch --branch main-source --no-tags https://github.com/narupilot/narupilot.git "$parent"
git -C "$parent" sparse-checkout set scripts/narupilot narupilot/deployment
git -C "$parent" checkout -q
git -C "$parent" fetch -q --filter=blob:none --no-tags origin 'refs/tags/narupilot/staging-ledger/*:refs/tags/narupilot/staging-ledger/*'
python3 "$(dirname "$0")/intake.py" --parent-repo "$parent" --mirror-ref origin/upstream --dev-ref origin/dev-source
