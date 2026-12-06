# Chaos Mesh Canary Targeting

Chaos Mesh is installed as part of the local platform setup through `scripts/platform-up.sh`.

The local Chaos Mesh configuration is stored in:

```text
platform/chaos-mesh.yaml
```

## Stable and Canary Labels

The Argo Rollout applies explicit labels to the stable and canary workloads:

```yaml
canaryMetadata:
  labels:
    rollout-role: canary

stableMetadata:
  labels:
    rollout-role: stable
```

This allows Chaos Mesh experiments to target the current canary without depending on ReplicaSet hashes or pod names, which change between rollout revisions.

To view the current canary:

```bash
kubectl get pods -n default \
  -l rollout-role=canary \
  --show-labels
```

To view the current stable workload:

```bash
kubectl get pods -n default \
  -l rollout-role=stable \
  --show-labels
```

## Canary-Only Test Fault

The example experiment is:

```text
k8s/chaos/test-canary-pod-failure.yaml
```

It uses the following selector:

```yaml
selector:
  namespaces:
    - default
  labelSelectors:
    rollout-role: canary
```

This selector should be reused by teammates implementing canary-specific fault scenarios.

Do not hardcode pod names or `rollouts-pod-template-hash` values.

## Apply the Test Fault

Validate the manifest first:

```bash
kubectl apply --dry-run=server \
  -f k8s/chaos/test-canary-pod-failure.yaml
```

Apply the experiment manually:

```bash
kubectl apply \
  -f k8s/chaos/test-canary-pod-failure.yaml
```

Inspect the experiment:

```bash
kubectl describe podchaos canary-pod-failure-test \
  -n chaos-mesh
```

## Remove the Test Fault

```bash
kubectl delete \
  -f k8s/chaos/test-canary-pod-failure.yaml
```

Verify that no PodChaos experiments remain:

```bash
kubectl get podchaos -n chaos-mesh
```

Normal platform startup does not apply any Chaos Mesh experiments. Experiment manifests under `k8s/chaos/` must be applied manually.