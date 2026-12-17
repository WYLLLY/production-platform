#!/usr/bin/env bash
# Synthetic staging only. Leaves baseline services running for inspection.
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
python3 scripts/bootstrap.py --verify-only
umask 077
evidence="$(mktemp -d "$PWD/.local/acceptance.XXXXXX")"
wrapper=(bash scripts/platform.sh baseline)
context="${PLATFORM_DOCKER_CONTEXT:-colima-production-platform}"

"${wrapper[@]}" config --quiet
"${wrapper[@]}" config --format json | python3 scripts/check_topology.py
"${wrapper[@]}" build payment-api ai-api ai-db
DOCKER_BUILDKIT=0 docker --context "$context" build --pull=false     -t production-platform-ai:unhealthy -f scripts/ai/Dockerfile.unhealthy scripts/ai
"${wrapper[@]}" up -d --wait --wait-timeout 180
"${wrapper[@]}" exec -T payment-api python - seed     <scripts/payment/wallet_probe.py >"$evidence/wallet.json"
wallet_id="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["wallet_id"])' "$evidence/wallet.json")"
python3 scripts/demo.py --wallet-fixture "$evidence/wallet.json" --output "$evidence/rollback.json"
python3 scripts/recovery/drill.py --context "$context" --project "${PLATFORM_PROJECT:-will-production-platform}"     --env-file .local/platform.env --compose-file compose.yaml     --compose-file compose.payment.yaml --compose-file compose.ai.yaml     --wallet-id "$wallet_id" --output "$evidence/restore.json"
printf 'Local evidence directory: %s\n' "$evidence"
