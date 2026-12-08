#!/usr/bin/env bash
# Run one T3-86 failure scenario against the local Kind cluster and verify
# the observed outcome matches the expected outcome.
#
# Usage:
#   scripts/run-scenario.sh <scenario-name>
#   scripts/run-scenario.sh scenarios/<name>.env
#
# The candidate revision created by patching the live Rollout is the
# release under test for T3-86 (see scenarios/README.md). The suite runs
# against the local Kind cluster only.
#
# Exit codes:
#   0  observed outcome matches the expected outcome, baseline restored
#   1  observed outcome differs, or the run itself failed
#   2  baseline restore or cleanup failed (reported even when the
#      verdict itself passed)
set -euo pipefail

# --- Cluster: one context and namespace throughout ---------------------------
# Verified: rollout "app" in namespace "default", container "app";
# Argo CD applications app-local and root-app in namespace argocd;
# load Job parcelpost-load.
KUBE_CONTEXT="${LOAD_CONTEXT:-kind-canary-pipeline}"
KUBE_NAMESPACE="${LOAD_NAMESPACE:-default}"
ROLLOUT="app"
CONTAINER="app"
LOAD_JOB="parcelpost-load"
ARGO_NAMESPACE="argocd"

KUBECTL=(kubectl --context "$KUBE_CONTEXT" --namespace "$KUBE_NAMESPACE")
KUBECTL_ARGOCD=(kubectl --context "$KUBE_CONTEXT" --namespace "$ARGO_NAMESPACE")
# kubectl refuses flags before a plugin name, so the context and namespace
# go after "argo rollouts" (verified).
ROLLOUTS=(kubectl argo rollouts --context "$KUBE_CONTEXT" --namespace "$KUBE_NAMESPACE")

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# --- Scenario ------------------------------------------------------------------
# The Makefile passes a bare scenario name (healthy); the regression checks
# pass an env file path. Accept both.
ENV_ARG="${1:-}"
if [[ -z "$ENV_ARG" ]]; then
  echo "Usage: $0 <scenario-name> | scenarios/<name>.env" >&2
  exit 1
fi
if [[ -f "$ENV_ARG" ]]; then
  ENV_FILE="$ENV_ARG"
elif [[ -f "scenarios/$ENV_ARG.env" ]]; then
  ENV_FILE="scenarios/$ENV_ARG.env"
else
  echo "No env file for scenario '$ENV_ARG' (looked for $ENV_ARG and scenarios/$ENV_ARG.env)." >&2
  exit 1
fi
# shellcheck disable=SC1090
source "$ENV_FILE"

# The env file names, verified from scenarios/*.env: SCENARIO_NAME,
# FAILURE_ERROR_RATE, FAILURE_LATENCY_MS, FAILURE_TARGET, EXPECTED_OUTCOME,
# SCENARIO_STATUS. The app reads the FAILURE_* names in the pod template,
# so no renaming happens here.
SCENARIO="${SCENARIO_NAME:-$(basename "$ENV_FILE" .env)}"
for var in EXPECTED_OUTCOME FAILURE_ERROR_RATE FAILURE_LATENCY_MS FAILURE_TARGET SCENARIO_STATUS; do
  if [[ -z "${!var+x}" ]]; then
    echo "$var is not set in $ENV_FILE." >&2
    exit 1
  fi
done
if [[ "$SCENARIO_STATUS" != "ready" ]]; then
  echo "Scenario $SCENARIO is not ready (SCENARIO_STATUS=$SCENARIO_STATUS). Refusing to run." >&2
  exit 1
fi
LOAD_RPS="${LOAD_RPS:-5}"
LOAD_DURATION="${LOAD_DURATION:-10m}"

# --- Run identity ---------------------------------------------------------------
RUN_ID="${SCENARIO}-$(date +%Y%m%d-%H%M%S)"
RUN_START_ISO="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
STATE_DIR="/tmp/t3-86-runs/$RUN_ID"
mkdir -p "$STATE_DIR"

PATCHED=0
LOAD_STARTED=0
ARGO_PAUSED=0
OUTPUTS_SAVED=0
CLEANUP_FAILED=0
STABLE_RS=""
STABLE_HASH=""
HEALTHY_REVISION=""

# --- Prerequisites ---------------------------------------------------------------
check_prerequisites() {
  for cmd in kubectl jq; do
    command -v "$cmd" >/dev/null 2>&1 || { echo "Missing required command: $cmd." >&2; exit 1; }
  done
  command -v kubectl-argo-rollouts >/dev/null 2>&1 \
    || { echo "The kubectl argo rollouts plugin is not installed." >&2; exit 1; }

  # Cluster reachable and rollout present, at a healthy baseline.
  "${KUBECTL[@]}" get rollout "$ROLLOUT" -o json > "$STATE_DIR/rollout-before.json" \
    || { echo "Rollout $ROLLOUT not found in namespace $KUBE_NAMESPACE (context $KUBE_CONTEXT)." >&2; exit 1; }
  local phase
  phase=$(jq -r '.status.phase' "$STATE_DIR/rollout-before.json")
  if [[ "$phase" != "Healthy" ]]; then
    echo "Baseline is not Healthy (phase=$phase). Restore the cluster before running a scenario." >&2
    exit 1
  fi

  # Refuse to start if a load Job is already running.
  if [[ -n "$("${KUBECTL[@]}" get job "$LOAD_JOB" --ignore-not-found -o name)" ]]; then
    echo "Load Job $LOAD_JOB already exists. Run 'make load ACTION=stop' first." >&2
    exit 1
  fi
}

# --- Baseline ---------------------------------------------------------------------
record_baseline() {
  # .status.stableRS holds the pod-template hash (verified), not the
  # ReplicaSet name. The stable ReplicaSet is named <rollout>-<hash>.
  local pod_hash
  pod_hash=$(jq -r '.status.stableRS' "$STATE_DIR/rollout-before.json")
  if [[ -z "$pod_hash" || "$pod_hash" == "null" ]]; then
    echo "Could not read the stable pod-template hash from the Rollout status." >&2
    exit 1
  fi
  STABLE_HASH="$pod_hash"
  STABLE_RS="$ROLLOUT-$pod_hash"
  HEALTHY_REVISION=$("${KUBECTL[@]}" get rs "$STABLE_RS" \
    -o jsonpath='{.metadata.annotations.rollout\.argoproj\.io/revision}' 2>/dev/null || true)
  if [[ -z "$HEALTHY_REVISION" ]]; then
    echo "Could not read the healthy revision from ReplicaSet $STABLE_RS." >&2
    exit 1
  fi
  echo "Healthy baseline: revision $HEALTHY_REVISION (stable ReplicaSet $STABLE_RS)."

  for app in root-app app-local; do
    "${KUBECTL_ARGOCD[@]}" get application "$app" -o json > "$STATE_DIR/app-$app-before.json" \
      || { echo "Argo CD Application $app not found." >&2; exit 1; }
  done
}

pause_argo() {
  # Same mechanism as the original runner: set automated.enabled to false.
  # The original syncPolicy is saved in record_baseline and restored later.
  for app in root-app app-local; do
    "${KUBECTL_ARGOCD[@]}" patch application "$app" --type=merge \
      -p '{"spec":{"syncPolicy":{"automated":{"enabled":false}}}}' >/dev/null
    echo "Paused Argo CD auto-sync for $app."
  done
  ARGO_PAUSED=1
}

# --- Candidate ----------------------------------------------------------------------
# Patch only the three FAILURE_* variables in the app container (by name).
# Unrelated environment settings survive because the patch is built from the
# live pod template. A fresh run annotation forces a new cohort, so the
# query window only contains the new cohort's observations.
patch_candidate() {
  local current patch
  current=$("${KUBECTL[@]}" get rollout "$ROLLOUT" -o json)
  patch=$(echo "$current" | jq -c \
    --arg c "$CONTAINER" --arg run "$RUN_ID" \
    --arg e "$FAILURE_ERROR_RATE" --arg l "$FAILURE_LATENCY_MS" --arg t "$FAILURE_TARGET" '
    (.spec.template.spec.containers | map(.name) | index($c)) as $ci
    | if $ci == null then error("container \($c) not found in the Rollout pod template") else . end
    | (.spec.template.spec.containers[$ci].env // null) as $env
    | (.spec.template.metadata // null) as $meta
    | (.spec.template.metadata.annotations // null) as $ann
    | (
        if $meta == null then
          [{op: "add", path: "/spec/template/metadata", value: {annotations: {"scenario-run-id": $run}}}]
        elif $ann == null then
          [{op: "add", path: "/spec/template/metadata/annotations", value: {"scenario-run-id": $run}}]
        else
          [{op: "add", path: "/spec/template/metadata/annotations/scenario-run-id", value: $run}]
        end
      ) + (
        if $env == null then
          [{op: "add", path: "/spec/template/spec/containers/\($ci)/env",
            value: [
              {name: "FAILURE_ERROR_RATE", value: $e},
              {name: "FAILURE_LATENCY_MS", value: $l},
              {name: "FAILURE_TARGET", value: $t}
            ]}]
        else
          [["FAILURE_ERROR_RATE", $e], ["FAILURE_LATENCY_MS", $l], ["FAILURE_TARGET", $t]] | map(
            . as [$k, $v]
            | ($env | map(.name) | index($k)) as $i
            | if $i == null then
                {op: "add", path: "/spec/template/spec/containers/\($ci)/env/-", value: {name: $k, value: $v}}
              else
                {op: "replace", path: "/spec/template/spec/containers/\($ci)/env/\($i)/value", value: $v}
              end
          )
        end
      )')
  "${KUBECTL[@]}" patch rollout "$ROLLOUT" --type=json -p "$patch" >/dev/null
  PATCHED=1
  echo "Patched candidate for run $RUN_ID (fault: error_rate=$FAILURE_ERROR_RATE latency_ms=${FAILURE_LATENCY_MS:-none} target=${FAILURE_TARGET:-none})."
}

# --- Load ----------------------------------------------------------------------------
start_load() {
  # Test-only: SKIP_LOAD=1 runs a scenario with no traffic, so the gates
  # see empty measurements (used by the no-data regression check).
  if [[ "${SKIP_LOAD:-0}" == "1" ]]; then
    echo "SKIP_LOAD=1: load not started (regression check only)."
    return 0
  fi
  make load ACTION=start RPS="$LOAD_RPS" DURATION="$LOAD_DURATION" \
    LOAD_CONTEXT="$KUBE_CONTEXT" LOAD_NAMESPACE="$KUBE_NAMESPACE"
  LOAD_STARTED=1
}

stop_load() {
  if [[ "$LOAD_STARTED" == "1" ]]; then
    make load ACTION=stop LOAD_CONTEXT="$KUBE_CONTEXT" LOAD_NAMESPACE="$KUBE_NAMESPACE" >/dev/null 2>&1 || true
    LOAD_STARTED=0
  fi
}

# --- Waiting and outputs ----------------------------------------------------------------
rollout_phase() {
  "${KUBECTL[@]}" get rollout "$ROLLOUT" -o jsonpath='{.status.phase}' 2>/dev/null || echo "Unknown"
}

wait_for_settled() {
  local i phase seen_progressing=0
  # Same logic as the original runner: wait for Progressing first, so a
  # stale pre-patch Healthy phase is never read as the result.
  for i in $(seq 1 120); do
    phase=$(rollout_phase)
    if [[ "$phase" == "Progressing" ]]; then
      seen_progressing=1
    fi
    if [[ "$seen_progressing" == "1" && ( "$phase" == "Healthy" || "$phase" == "Paused" || "$phase" == "Degraded" ) ]]; then
      echo "Rollout settled: $phase."
      return 0
    fi
    sleep 5
  done
  echo "Rollout did not settle (last phase: $(rollout_phase))." >&2
  "${ROLLOUTS[@]}" get rollout "$ROLLOUT" >&2 || true
  return 1
}

save_outputs() {
  if [[ "$OUTPUTS_SAVED" == "1" ]]; then return 0; fi
  "${ROLLOUTS[@]}" get rollout "$ROLLOUT" > "$STATE_DIR/rollout-after.txt" 2>&1 || true
  "${KUBECTL[@]}" get rollout "$ROLLOUT" -o json > "$STATE_DIR/rollout-after.json" 2>&1 || true
  "${KUBECTL[@]}" get analysisrun -o json > "$STATE_DIR/analysisruns.json" 2>&1 || true
  OUTPUTS_SAVED=1
  echo "Saved rollout and AnalysisRun outputs to $STATE_DIR."
}

# AnalysisRuns created by this run only: this rollout's runs, created after
# the run started. Stale runs from earlier revisions never count.
this_run_analysisruns() {
  jq --arg start "$RUN_START_ISO" '
    [.items[]
     | select(.metadata.name | startswith("app-"))
     | select(.metadata.creationTimestamp >= $start)]' \
    "$STATE_DIR/analysisruns.json"
}

# --- Outcome validation -------------------------------------------------------------------
expected_metric() {
  case "$SCENARIO" in
    error-spike|single-failing-endpoint|borderline) echo "shipment-error-rate" ;;
    latency-regression) echo "shipment-p95-latency" ;;
    *) echo "" ;;
  esac
}

# Gate values, from the AnalysisTemplates: the error rate is a fraction
# (0.05 = 5%) and p95 latency is in seconds (0.25 = 250 ms). A value of
# "[]" means the query returned no data and does not verify the scenario.
metric_value_in_band() {
  local metric="$1" value="$2" low high
  # Measurement values arrive as a JSON array string like "[0.1201]".
  # Strip the brackets to get the bare number; "[]" becomes empty.
  value="${value#[}"
  value="${value%]}"
  case "$metric" in
    shipment-error-rate) low=0.05; high=0.20 ;;
    shipment-p95-latency) low=0.25; high=0.5 ;;
    *) return 1 ;;
  esac
  awk -v v="$value" -v lo="$low" -v hi="$high" \
    'BEGIN { if (v ~ /^-?[0-9]*\.?[0-9]+$/ && v > lo && v < hi) exit 0; exit 1 }'
}

# Returns 0 when the observed outcome matches the expected one.
assert_outcome() {
  local phase runs_json count metric value
  phase=$(rollout_phase)
  runs_json=$(this_run_analysisruns)
  count=$(echo "$runs_json" | jq 'length')
  echo "Run $RUN_ID: rollout phase=$phase, AnalysisRuns from this run: $count."

  if [[ "$count" == "0" ]]; then
    echo "VERDICT: FAIL — no AnalysisRuns were created for this run." >&2
    return 1
  fi

  case "$EXPECTED_OUTCOME" in
    promote)
      if [[ "$phase" == "Healthy" ]] && \
         [[ "$(echo "$runs_json" | jq -r '[.[].status.phase] | all(. == "Successful")')" == "true" ]]; then
        echo "VERDICT: PASS — rollout Healthy, all AnalysisRuns Successful."
        return 0
      fi
      ;;
    abort)
      metric=$(expected_metric)
      if [[ "$phase" == "Degraded" ]] && \
         [[ "$(echo "$runs_json" | jq -r --arg m "$metric" \
           '[.[].status.metricResults[]? | select(.name == $m) | .phase] | any(. == "Failed")')" == "true" ]]; then
        echo "VERDICT: PASS — rollout Degraded, gate $metric Failed."
        return 0
      fi
      ;;
    pause)
      metric=$(expected_metric)
      if [[ "$phase" == "Paused" ]]; then
        while IFS= read -r value; do
          [[ -z "$value" ]] && continue
          if metric_value_in_band "$metric" "$value"; then
            echo "VERDICT: PASS — rollout Paused, $metric borderline at $value."
            return 0
          fi
        done < <(echo "$runs_json" | jq -r --arg m "$metric" '
          .[].status.metricResults[]? | select(.name == $m) | .measurements[-1].value // empty')
        echo "VERDICT: FAIL — rollout Paused but $metric has no numeric borderline measurement; missing traffic also pauses, so this does not verify the scenario." >&2
        return 1
      fi
      ;;
  esac

  echo "VERDICT: FAIL — observed phase=$phase, expected outcome=$EXPECTED_OUTCOME." >&2
  echo "AnalysisRuns for this run:" >&2
  echo "$runs_json" | jq -r '.[] | .metadata.name + " phase=" + .status.phase + " " + ([.status.metricResults[]? | .name + ":" + .phase] | join(" "))' >&2
  return 1
}

# --- Restore -------------------------------------------------------------------------------
restore_baseline() {
  local phase
  phase=$(rollout_phase)
  # Abort a paused or progressing rollout so the undo starts from stable.
  # The plugin's abort takes the rollout name directly (no "rollout" word),
  # as in the original runner.
  case "$phase" in
    Paused|Progressing)
      "${ROLLOUTS[@]}" abort "$ROLLOUT" >/dev/null 2>&1 || true
      sleep 5
      ;;
  esac
  echo "Undoing to the recorded healthy revision $HEALTHY_REVISION..."
"${ROLLOUTS[@]}" undo "$ROLLOUT" --to-revision="$HEALTHY_REVISION" >/dev/null \
  || { echo "Undo to revision $HEALTHY_REVISION failed." >&2; return 1; }

# Wait for the undo's canary to start (Progressing) before judging its
# outcome. Right after an abort the phase still reads Degraded from the
# aborted canary, which is stale, not the new canary failing.
local start_tries=0
while [[ $start_tries -lt 12 ]]; do
  if [[ "$(rollout_phase)" == "Progressing" ]]; then break; fi
  start_tries=$((start_tries + 1))
  sleep 5
done

# A full canary re-promotion takes about 5-6 minutes. Wait up to 8.
  # If the undo's canary pauses on a no-data (Inconclusive) gate, promote
  # past it automatically so the restore completes without a human.
  # Never promote past a real failure: a Degraded phase, or a pause for
  # any reason other than Inconclusive, fails the restore.
  local tries=0 promotes=0 message
  while [[ $tries -lt 48 ]]; do
    phase=$(rollout_phase)
    if [[ "$phase" == "Healthy" ]]; then break; fi
    if [[ "$phase" == "Degraded" ]]; then
      echo "The restore canary failed a gate (phase Degraded); not promoting past a real failure." >&2
      return 1
    fi
    if [[ "$phase" == "Paused" && $promotes -lt 3 ]]; then
      message=$("${KUBECTL[@]}" get rollout "$ROLLOUT" -o jsonpath='{.status.message}' 2>/dev/null || true)
      if [[ "$message" == *"Inconclusive"* ]]; then
        echo "Restore paused on a no-data gate ($message); promoting automatically (attempt $((promotes + 1))/3)."
        "${ROLLOUTS[@]}" promote "$ROLLOUT" >/dev/null 2>&1 || true
        promotes=$((promotes + 1))
      else
        echo "Restore paused for another reason ($message); not promoting." >&2
        return 1
      fi
    fi
    tries=$((tries + 1))
    sleep 10
  done
  if [[ "$(rollout_phase)" != "Healthy" ]]; then
    echo "Baseline did not return to Healthy after undo." >&2
    return 1
  fi

local current_hash canary_weight current_image baseline_image fault_vars
current_hash=$("${KUBECTL[@]}" get rollout "$ROLLOUT" -o jsonpath='{.status.stableRS}')
canary_weight=$("${KUBECTL[@]}" get rollout "$ROLLOUT" -o jsonpath='{.status.canary.weight}' 2>/dev/null || true)
# The undo adds a rollout-role label to the restored template, so the
# pod-template hash can differ from the recorded baseline hash even
# when the functional template is identical. Verify the baseline by
# image and clean env instead of the exact hash.
current_image=$("${KUBECTL[@]}" get rs "$ROLLOUT-$current_hash" -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null || true)
baseline_image=$("${KUBECTL[@]}" get rs "$ROLLOUT-$STABLE_HASH" -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null || true)
if [[ -z "$current_image" || -z "$baseline_image" || "$current_image" != "$baseline_image" ]]; then
  echo "Stable image is ${current_image:-unknown}, expected ${baseline_image:-unknown}." >&2
  return 1
fi
fault_vars=$("${KUBECTL[@]}" get rs "$ROLLOUT-$current_hash" -o jsonpath='{.spec.template.spec.containers[0].env[*].name}' 2>/dev/null || true)
if [[ "$fault_vars" == *"FAILURE_"* ]]; then
  echo "Stable template still carries fault-injection env vars ($fault_vars)." >&2
  return 1
fi
  if [[ -n "$canary_weight" && "$canary_weight" != "0" ]]; then
    echo "Canary still serves weight $canary_weight after restore." >&2
    return 1
  fi
  echo "Baseline restored: revision $HEALTHY_REVISION Healthy, stable serving 100%."
  return 0
}

restore_argo() {
  # Test-only: FAIL_CLEANUP=1 simulates an Argo restore failure, so the
  # cleanup-failure regression check can verify exit code 2.
  if [[ "${FAIL_CLEANUP:-0}" == "1" ]]; then
    echo "Simulated Argo restore failure (FAIL_CLEANUP=1)." >&2
    return 1
  fi
  local app saved sync tries=0
  for app in app-local root-app; do
    saved=$(jq -c '.spec.syncPolicy' "$STATE_DIR/app-$app-before.json")
    "${KUBECTL_ARGOCD[@]}" patch application "$app" --type=merge \
      -p "{\"spec\":{\"syncPolicy\":$saved}}" >/dev/null \
      || { echo "Failed to restore Argo CD sync settings for $app." >&2; return 1; }
  done
# Argo can keep a stale OutOfSync status after the syncPolicy is
# restored. Force a hard refresh so the poll below reads fresh state.
for app in app-local root-app; do
  "${KUBECTL_ARGOCD[@]}" annotate application "$app" \
    argocd.argoproj.io/refresh=hard --overwrite >/dev/null 2>&1 || true
done
while [[ $tries -lt 12 ]]; do
    sync=$("${KUBECTL_ARGOCD[@]}" get application app-local root-app \
      -o jsonpath='{.items[*].status.sync.status}' 2>/dev/null || true)
    if [[ "$sync" == "Synced Synced" ]]; then
      echo "Argo CD auto-sync restored for app-local and root-app (both Synced)."
      return 0
    fi
    tries=$((tries + 1))
    sleep 5
  done
  echo "Argo CD applications did not return to Synced (status: ${sync:-unknown})." >&2
  return 1
}

# Runs on success, failure, or interruption. A cleanup failure is reported
# with exit code 2 even when the verdict itself passed.
cleanup() {
  local rc=$?
  set +e
  if [[ "$PATCHED" == "1" ]]; then
    # Restart a fresh load for the restore so the undo's canary has
    # traffic from the start (its gates need data to pass). Force the
    # load on even for the no-data regression check (SKIP_LOAD).
    stop_load
    SKIP_LOAD=0
    start_load
    restore_baseline || CLEANUP_FAILED=1
    stop_load
  else
    stop_load
  fi
  save_outputs
  if [[ "$ARGO_PAUSED" == "1" ]]; then
    restore_argo || CLEANUP_FAILED=1
  fi
  if [[ "$CLEANUP_FAILED" == "1" ]]; then
    echo "CLEANUP FAILED — the baseline or the Argo CD settings were not fully restored (see above). Exit code 2." >&2
    exit 2
  fi
  exit "$rc"
}
trap cleanup EXIT

# --- Main --------------------------------------------------------------------------------------
check_prerequisites
record_baseline
pause_argo
patch_candidate
start_load
if ! wait_for_settled; then
  echo "The Rollout did not settle. The run is recorded as a failure." >&2
  exit 1
fi
stop_load
save_outputs

if assert_outcome; then
  echo "Run $RUN_ID finished: verdict PASS. Outputs in $STATE_DIR."
  exit 0
else
  echo "Run $RUN_ID finished: verdict FAIL. Outputs in $STATE_DIR." >&2
  exit 1
fi