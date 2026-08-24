#!/bin/bash
set -e
PROXY=http://192.168.10.190:7890
export http_proxy=$PROXY
export https_proxy=$PROXY
export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,.cluster.local,.svc,metadata
export KUBECONFIG=/home/raiden/.kube/config

DEPLOY=/home/raiden/k3s-deploy

# 添加 Helm 仓库
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo update

# 命名空间
kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -

# 安装监控 kube-prometheus-stack
helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  -n monitoring -f "$DEPLOY/kube-prometheus-stack-values.yaml"

# 安装日志 Loki
helm upgrade --install loki grafana/loki \
  -n monitoring -f "$DEPLOY/loki-values.yaml"

# 安装日志采集 Promtail
helm upgrade --install promtail grafana/promtail \
  -n monitoring -f "$DEPLOY/promtail-values.yaml"

echo "OBS_STACK_DONE"