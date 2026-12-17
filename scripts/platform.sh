#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
project="${PLATFORM_PROJECT:-will-production-platform}"
[[ "$project" =~ ^will-production-platform(-[a-z0-9]{1,16})?$ ]] || {
  echo "Use a staging project name with the will-production-platform prefix" >&2
  exit 2
}
context="${PLATFORM_DOCKER_CONTEXT:-colima-production-platform}"
case "$context" in
  colima-production-platform)
    expected="unix://$HOME/.colima/production-platform/docker.sock"
    ;;
  colima-audit-fix-*)
    [[ "$context" =~ ^colima-audit-fix-[a-z0-9]{1,16}$ && "$project" == will-production-platform-audit ]] || {
      echo "Use the isolated audit project with an audit Colima profile" >&2
      exit 2
    }
    expected="unix://$HOME/.colima/${context#colima-}/docker.sock"
    ;;
  default)
    [[ "$(uname -s)" == Linux ]] || { echo "Use the dedicated Colima context on macOS" >&2; exit 2; }
    expected='unix:///var/run/docker.sock'
    ;;
  *)
    echo "Use the lab's own Colima context or the local Linux engine" >&2
    exit 2
    ;;
esac
[[ -z "${DOCKER_HOST:-}" ]] || { echo "Unset DOCKER_HOST before running staging" >&2; exit 2; }
[[ "$(docker context inspect "$context" --format '{{.Endpoints.docker.Host}}')" == "$expected" ]] ||
  { echo "Docker endpoint does not match the local lab" >&2; exit 2; }

if [[ "${1:-}" == "image-id" ]]; then
  [[ $# == 2 && "$2" =~ ^[a-f0-9]{64}$ ]] || { echo "Invalid container ID" >&2; exit 2; }
  exec docker --context "$context" inspect --type container --format '{{.Image}}' "$2"
fi

files=(-f compose.yaml -f compose.payment.yaml -f compose.ai.yaml)
case "${1:-}" in
  baseline) shift ;;
  unhealthy) shift; files+=(-f scripts/ai/unhealthy.override.yaml) ;;
  *) echo "Use: bash scripts/platform.sh baseline|unhealthy <compose arguments>" >&2; exit 2 ;;
esac

exec docker --context "$context" compose --env-file .local/platform.env --project-name "$project" "${files[@]}" "$@"
