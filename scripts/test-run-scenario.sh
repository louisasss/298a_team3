#!/usr/bin/env bash
# Regression checks for the T3-86 scenario runner (live, against Kind).
#
# Each check runs the suite against the local Kind cluster, asserts the
# runner's exit code, and confirms the baseline is Healthy afterwards.
# About 20 minutes for all four checks.
#
# Usage:
#   scripts/test-run-scenario.sh [all|unexpected-outcome|no-data-pause|cleanup-failure|back-to-back]
set -uo pipefail

KUBE_CONTEXT="${LOAD_CONTEXT:-kind-canary-pipeline}"
KUBE_NAMESPACE="${LOAD_NAMESPACE:-default}"
KUBECTL=(kubectl --context "$KUBE_CONTEXT" --namespace "$KUBE_NAMESPACE")
KUBECTL_ARGOCD=(kubectl --context "$KUBE_CONTEXT" --namespace argocd)
REGRESSION_DIR="/tmp/t3-86-regression"
mkdir -p "$REGRESSION_DIR"

cd "$(dirname "${BASH_SOURCE[0]}")/.."

PASS_COUNT=0
FAIL_COUNT=0
FAILED_CHECKS=()

# The baseline is Healthy, the canary serves no traffic, and both Argo
# applications report Synced.
assert_baseline_healthy() {
  local phase canary_weight sync
  phase=$("${KUBECTL[@]}" get rollout app -o jsonpath='{.status.phase}')
  [[ "$phase" == "Healthy" ]] || { echo "Baseline phase is $phase, expected Healthy." >&2; return 1; }
  canary_weight=$("${KUBECTL[@]}" get rollout app -o jsonpath='{.status.canary.weight}' 2>/dev/null || true)
  [[ -z "$canary_weight" || "$canary_weight" == "0" ]] || { echo "Canary still serves weight $canary_weight." >&2; return 1; }
  sync=$("${KUBECTL_ARGOCD[@]}" get application app-local root-app -o jsonpath='{.items[*].status.sync.status}' 2>/dev/null || true)
  [[ "$sync" == "Synced Synced" ]] || { echo "Argo CD sync status is '${sync:-unknown}', expected 'Synced Synced'." >&2; return 1; }
  return 0
}

# Restore both Argo applications from a run's saved sync policy.
restore_argo_from_state() {
  local state_dir="$1" app saved tries=0 sync
  for app in app-local root-app; do
    saved=$(jq -c '.spec.syncPolicy' "$state_dir/app-$app-before.json")
    "${KUBECTL_ARGOCD[@]}" patch application "$app" --type=merge \
      -p "{\"spec\":{\"syncPolicy\":$saved}}" >/dev/null || return 1
  done
  while [[ $tries -lt 12 ]]; do
    sync=$("${KUBECTL_ARGOCD[@]}" get application app-local root-app \
      -o jsonpath='{.items[*].status.sync.status}' 2>/dev/null || true)
    [[ "$sync" == "Synced Synced" ]] && return 0
    tries=$((tries + 1))
    sleep 5
  done
  echo "Argo CD applications did not return to Synced." >&2
  return 1
}

run_check() {
  local name="$1"
  echo "=== Check: $name ==="
  if "$name"; then
    echo "PASS: $name"
    PASS_COUNT=$((PASS_COUNT + 1))
  else
    echo "FAIL: $name" >&2
    FAIL_COUNT=$((FAIL_COUNT + 1))
    FAILED_CHECKS+=("$name")
  fi
}

check_unexpected_outcome() {
  # Healthy always promotes, so expecting an abort must fail the command.
  local env_file="$REGRESSION_DIR/wrong-expectation.env" rc=0
  sed 's/^EXPECTED_OUTCOME=.*/EXPECTED_OUTCOME=abort/' scenarios/healthy.env > "$env_file"
  scripts/run-scenario.sh "$env_file" > "$REGRESSION_DIR/unexpected-outcome.log" 2>&1 || rc=$?
  if [[ "$rc" != "1" ]]; then
    echo "Expected exit code 1, got $rc." >&2
    return 1
  fi
  assert_baseline_healthy
}

check_no_data_pause() {
  # No traffic: the gates see empty measurements, so the pause must not
  # verify the scenario. The runner must fail the command.
  local rc=0
  SKIP_LOAD=1 scripts/run-scenario.sh scenarios/borderline.env \
    > "$REGRESSION_DIR/no-data-pause.log" 2>&1 || rc=$?
  if [[ "$rc" != "1" ]]; then
    echo "Expected exit code 1, got $rc." >&2
    return 1
  fi
  grep -q "no numeric borderline measurement" "$REGRESSION_DIR/no-data-pause.log" \
    || { echo "The failure reason was not the missing measurement." >&2; return 1; }
  assert_baseline_healthy
}

check_cleanup_failure() {
  # FAIL_CLEANUP=1 makes the Argo restore fail, so the runner must exit 2.
  # The check then restores Argo itself from the runner's saved state.
  local rc=0 state_dir
  FAIL_CLEANUP=1 scripts/run-scenario.sh scenarios/healthy.env \
    > "$REGRESSION_DIR/cleanup-failure.log" 2>&1 || rc=$?
  if [[ "$rc" != "2" ]]; then
    echo "Expected exit code 2, got $rc." >&2
    return 1
  fi
  grep -q "CLEANUP FAILED" "$REGRESSION_DIR/cleanup-failure.log" \
    || { echo "The cleanup failure was not reported." >&2; return 1; }
  state_dir=$(ls -dt /tmp/t3-86-runs/*/ | head -1)
  restore_argo_from_state "$state_dir" || return 1
  assert_baseline_healthy
}

check_back_to_back() {
  # The same scenario twice in a row. Each run must pass with its own run
  # ID and must not read the other run's AnalysisRuns.
  local rc1=0 rc2=0 id1 id2
  scripts/run-scenario.sh scenarios/borderline.env \
    > "$REGRESSION_DIR/back-to-back-1.log" 2>&1 || rc1=$?
  [[ "$rc1" == "0" ]] || { echo "First run exited $rc1, expected 0." >&2; return 1; }
  assert_baseline_healthy || return 1
  scripts/run-scenario.sh scenarios/borderline.env \
    > "$REGRESSION_DIR/back-to-back-2.log" 2>&1 || rc2=$?
  [[ "$rc2" == "0" ]] || { echo "Second run exited $rc2, expected 0." >&2; return 1; }
  id1=$(grep -o 'Run [^ ]* finished' "$REGRESSION_DIR/back-to-back-1.log" | awk '{print $2}')
  id2=$(grep -o 'Run [^ ]* finished' "$REGRESSION_DIR/back-to-back-2.log" | awk '{print $2}')
  [[ -n "$id1" && -n "$id2" && "$id1" != "$id2" ]] \
    || { echo "Run IDs were not unique ($id1 vs $id2)." >&2; return 1; }
  assert_baseline_healthy
}

main() {
  local selection="${1:-all}"
  case "$selection" in
    all)
      run_check check_unexpected_outcome
      run_check check_no_data_pause
      run_check check_cleanup_failure
      run_check check_back_to_back
      ;;
    unexpected-outcome) run_check check_unexpected_outcome ;;
    no-data-pause) run_check check_no_data_pause ;;
    cleanup-failure) run_check check_cleanup_failure ;;
    back-to-back) run_check check_back_to_back ;;
    *)
      echo "Usage: $0 [all|unexpected-outcome|no-data-pause|cleanup-failure|back-to-back]" >&2
      exit 1
      ;;
  esac
  echo "=== Regression summary: $PASS_COUNT passed, $FAIL_COUNT failed ==="
  if [[ "$FAIL_COUNT" != "0" ]]; then
    echo "Failed checks: ${FAILED_CHECKS[*]}" >&2
    exit 1
  fi
  exit 0
}

main "$@"