#!/usr/bin/env bash
set -euo pipefail

ARGO_ROLLOUTS_CHART_VERSION="2.43.8"
ARGOCD_CHART_VERSION="10.11.7"
PROMETHEUS_CHART_VERSION="92.14.1"
CHAOS_MESH_CHART_VERSION="2.8.9"

echo "Adding Helm repositories..."

helm repo add argo https://argoproj.github.io/argo-helm --force-update
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts --force-update
helm repo add chaos-mesh https://charts.chaos-mesh.org --force-update

helm repo update

echo "Installing Argo Rollouts..."

helm upgrade --install argo-rollouts argo/argo-rollouts \
  --namespace argo-rollouts \
  --create-namespace \
  --version "${ARGO_ROLLOUTS_CHART_VERSION}" \
  --values platform/argo-rollouts.yaml \
  --wait \
  --timeout 5m

echo "Installing Argo CD..."

helm upgrade --install argocd argo/argo-cd \
  --namespace argocd \
  --create-namespace \
  --version "${ARGOCD_CHART_VERSION}" \
  --values platform/argo-cd.yaml \
  --wait \
  --timeout 10m

echo "Installing Chaos Mesh..."

helm upgrade --install chaos-mesh chaos-mesh/chaos-mesh \
  --namespace chaos-mesh \
  --create-namespace \
  --version "${CHAOS_MESH_CHART_VERSION}" \
  --values platform/chaos-mesh.yaml \
  --timeout 15m

echo "Waiting for Chaos Mesh controller to become ready..."

kubectl rollout status deployment/chaos-controller-manager \
  --namespace chaos-mesh \
  --timeout 10m

echo "Waiting for Chaos Mesh daemon to become ready..."

kubectl rollout status daemonset/chaos-daemon \
  --namespace chaos-mesh \
  --timeout 10m

echo "Installing kube-prometheus-stack..."

helm upgrade --install kube-prometheus-stack \
  prometheus-community/kube-prometheus-stack \
  --namespace monitoring \
  --create-namespace \
  --version "${PROMETHEUS_CHART_VERSION}" \
  --values platform/kube-prometheus-stack.yaml \
  --set-file 'grafana.dashboards.parcelpost.parcelpost-rollout.json=platform/dashboards/parcelpost-rollout.json'

echo "Waiting for Prometheus Operator to become ready..."

kubectl rollout status deployment/kube-prometheus-stack-operator \
  --namespace monitoring \
  --timeout 10m

echo "Waiting for Prometheus to become ready..."

kubectl rollout status statefulset/prometheus-kube-prometheus-stack-prometheus \
  --namespace monitoring \
  --timeout 10m

echo "Waiting for Grafana to become ready..."

kubectl rollout status deployment/kube-prometheus-stack-grafana \
  --namespace monitoring \
  --timeout 10m

echo "Installing Sealed Secrets controller..."

kubectl apply -f https://github.com/bitnami/sealed-secrets/releases/download/v0.41.2/controller.yaml

kubectl wait --for=condition=Established crd/sealedsecrets.bitnami.com --timeout=5m

kubectl rollout status deployment/sealed-secrets-controller --namespace kube-system --timeout=5m


echo "Configuring agent API key Secret..."

if [[ -n "${AGENT_API_KEY:-}" ]]; then
  kubectl create secret generic agent-api-key \
    --namespace default \
    --from-literal=API_KEY="${AGENT_API_KEY}" \
    --dry-run=client \
    -o yaml \
    | kubectl apply -f -

  echo "Agent API key Secret configured."
else
  echo "AGENT_API_KEY not set; skipping agent API key Secret."
fi

echo "Platform stack installed successfully."
