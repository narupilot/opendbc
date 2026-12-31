#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"

regular() {
  python scripts/narupilot/check_dbc.py
  python -m unittest discover -s tests/narupilot -p 'test_vehicle.py'
  python -m unittest discover -s opendbc/can/tests
  for module in opendbc.car.tests.test_can_fingerprint opendbc.car.tests.test_fw_fingerprint \
    opendbc.car.tests.test_car_interfaces opendbc.car.tests.test_docs \
    opendbc.car.tests.test_lateral_limits opendbc.car.tests.test_platform_configs \
    opendbc.car.tests.test_routes opendbc.car.tests.test_vehicle_model; do
    python -m unittest "$module"
  done
  python scripts/narupilot/check_dataset.py --public
}

models() {
  local job="${1:?provide model shard 0-3}"
  [[ "$job" =~ ^[0-3]$ ]] || { echo "Invalid model shard" >&2; return 2; }
  CI=1 MAX_EXAMPLES=1 NUM_JOBS=4 JOB_ID="$job" python opendbc/car/tests/test_models.py
}

safety() {
  bash opendbc/safety/tests/test.sh
  python -m unittest discover -s tests/narupilot -p test_control_guard.py
}

case "${1:-all}" in
  regular) regular ;;
  models) models "${2:-}" ;;
  safety) safety ;;
  all) regular; for job in 0 1 2 3; do models "$job"; done; safety ;;
  *) echo "Usage: $0 [all|regular|models 0-3|safety]" >&2; exit 2 ;;
esac
