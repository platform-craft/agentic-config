#!/usr/bin/env bash
set -euo pipefail
TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REWARD_PATH="${VERIFIER_REWARD_PATH:-/logs/verifier/reward.json}"
python3 "${TEST_DIR}/checks.py" "${PWD}" "${REWARD_PATH}"
