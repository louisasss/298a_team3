#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: $0 <scenario-name>" >&2
  exit 1
fi

SCENARIO="$1"
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SCENARIO_FILE="$ROOT_DIR/scenarios/$SCENARIO.env"
cd "$ROOT_DIR"

if [[ ! -f "$SCENARIO_FILE" ]]; then
  echo "Scenario file not found: $SCENARIO_FILE" >&2
  exit 1
fi

source "$SCENARIO_FILE"

if [[ "${SCENARIO_STATUS:-}" != "ready" ]]; then
  echo "Scenario $SCENARIO is not ready: ${SCENARIO_STATUS:-unknown}" >&2
  exit 1
fi

LOAD_RPS="${LOAD_RPS:-5}"
LOAD_DURATION="${LOAD_DURATION:-10m}"
APPLIED=0
LOAD_STARTED=0

pause_argocd() {
  kubectl patch application root-app -n argocd --type merge -p '{"spec":{"syncPolicy":{"automated":{"enabled":false}}}}' >/dev/null
  kubectl patch application app-local -n argocd --type merge -p '{"spec":{"syncPolicy":{"automated":{"enabled":false}}}}' >/dev/null
}

patch_failure_env() {
  local env_json
  env_json=$(jq -cn \
    --arg rate "$FAILURE_ERROR_RATE" \
    --arg latency "$FAILURE_LATENCY_MS" \
    --arg target "$FAILURE_TARGET" \
    '[
      {name:"POSTGRES_USER", valueFrom:{secretKeyRef:{name:"postgres-credentials", key:"username"}}},
      {name:"POSTGRES_PASSWORD", valueFrom:{secretKeyRef:{name:"postgres-credentials", key:"password"}}},
      {name:"DATABASE_URL", value:"postgresql+psycopg://$(POSTGRES_USER):$(POSTGRES_PASSWORD)@postgres:5432/parcelpost"},
      {name:"FAILURE_ERROR_RATE", value:$rate},
      {name:"FAILURE_LATENCY_MS", value:$latency},
      {name:"FAILURE_TARGET", value:$target}
    ]')
  kubectl patch rollout app --type=json -p "[{\"op\":\"replace\",\"path\":\"/spec/template/spec/containers/0/env\",\"value\":$env_json}]" >/dev/null
}

wait_for_settled() {
  local i phase seen_progressing=0
  for i in $(seq 1 120); do
    phase=$(kubectl get rollout app -o jsonpath='{.status.phase}' 2>/dev/null || true)
    if [[ "$phase" == "Progressing" ]]; then
      seen_progressing=1
    fi
    if [[ "$seen_progressing" == "1" && ( "$phase" == "Healthy" || "$phase" == "Paused" || "$phase" == "Degraded" ) ]]; then
      echo "Rollout settled: $phase"
      return 0
    fi
    sleep 5
  done
  echo "Rollout did not settle" >&2
  kubectl argo rollouts get rollout app >&2 || true
  return 1
}

reset_healthy() {
  if [[ "$LOAD_STARTED" == "1" ]]; then
    make load ACTION=stop >/dev/null || true
  fi
  if [[ "$APPLIED" == "1" ]]; then
    echo "Resetting app to healthy..."
    kubectl argo rollouts abort app >/dev/null || true
    sleep 10
    kubectl argo rollouts get rollout app || true
    echo "Reset complete."
  fi
}

# NOTE: Argo CD stays paused for the whole local session.
# Restore it manually once all scenarios are done.
trap reset_healthy EXIT

echo "Scenario: $SCENARIO_NAME"
echo "Expected outcome: $EXPECTED_OUTCOME"
echo "FAILURE_ERROR_RATE=$FAILURE_ERROR_RATE"
echo "FAILURE_LATENCY_MS=$FAILURE_LATENCY_MS"
echo "FAILURE_TARGET=$FAILURE_TARGET"

kubectl get rollout app >/dev/null
pause_argocd
patch_failure_env
APPLIED=1
make load ACTION=start RPS="$LOAD_RPS" DURATION="$LOAD_DURATION"
LOAD_STARTED=1
wait_for_settled
make load ACTION=stop
LOAD_STARTED=0

kubectl argo rollouts get rollout app
kubectl get analysisrun -n default
echo "Scenario load window complete."