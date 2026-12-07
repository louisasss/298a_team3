#!/usr/bin/env bash
set -euo pipefail

case "${ACTION:-}" in
  start|stop) ;;
  *)
    echo "Use make load ACTION=start or make load ACTION=stop." >&2
    exit 2
    ;;
esac

if [[ "$ACTION" == start ]]; then
  if [[ ! "${RPS:-}" =~ ^[1-9][0-9]*$ ]]; then
    echo "RPS must be a positive integer." >&2
    exit 2
  fi
  if [[ ! "${DURATION:-}" =~ ^([1-9][0-9]{0,3})(s|m)$ ]]; then
    echo "DURATION must be a positive number followed by s or m (for example, 10m)." >&2
    exit 2
  fi
  seconds=${BASH_REMATCH[1]}
  if [[ "${BASH_REMATCH[2]}" == m ]]; then
    seconds=$((seconds * 60))
  fi
  # Leave two minutes of the Job's 30-minute deadline for scheduling and shutdown.
  if (( seconds > 1680 )); then
    echo "DURATION must be at most 28 minutes." >&2
    exit 2
  fi
fi

context=${LOAD_CONTEXT:-}
if [[ -z "$context" ]]; then
  context=$(kubectl config current-context)
fi
namespace=${LOAD_NAMESPACE:-default}
kubectl_args=(--context="$context" --namespace="$namespace")
job=parcelpost-load
printf 'Load %s in context %s, namespace %s\n' "$ACTION" "$context" "$namespace"

if [[ "$ACTION" == stop ]]; then
  kubectl "${kubectl_args[@]}" delete job "$job" --ignore-not-found --wait=true
  exit
fi

existing=$(kubectl "${kubectl_args[@]}" get job "$job" --ignore-not-found -o name)
if [[ -n "$existing" ]]; then
  echo "Job $job already exists. Save its logs if needed and run make load ACTION=stop before starting again." >&2
  exit 1
fi

scratch=$(mktemp -d)
cleanup() {
  rm -f -- "$scratch"/{job.yaml,kustomization.yaml,parcelpost.js,rendered.yaml,configmap.yaml,run.yaml}
  rmdir -- "$scratch"
}
trap cleanup EXIT
cp load/job.yaml load/kustomization.yaml load/parcelpost.js "$scratch/"
cat >> "$scratch/kustomization.yaml" <<EOF

patches:
  - target:
      kind: Job
      name: $job
    patch: |-
      apiVersion: batch/v1
      kind: Job
      metadata:
        name: $job
      spec:
        template:
          spec:
            containers:
              - name: k6
                env:
                  - name: RPS
                    value: "$RPS"
                  - name: DURATION
                    value: "$DURATION"
EOF

kubectl kustomize "$scratch" > "$scratch/rendered.yaml"
# Apply the reusable ConfigMap before creating the Job. Create rejects a competing start.
awk '/^---[[:space:]]*$/ { exit } { print }' "$scratch/rendered.yaml" > "$scratch/configmap.yaml"
awk 'document { print } /^---[[:space:]]*$/ { document = 1 }' "$scratch/rendered.yaml" > "$scratch/run.yaml"
grep -q '^kind: ConfigMap' "$scratch/configmap.yaml"
grep -q '^kind: Job' "$scratch/run.yaml"
kubectl "${kubectl_args[@]}" apply -f "$scratch/configmap.yaml"
kubectl "${kubectl_args[@]}" create -f "$scratch/run.yaml"
