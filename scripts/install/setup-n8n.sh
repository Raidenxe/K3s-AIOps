#!/bin/bash
# 部署 n8n（官方 chart，standalone 模式）到 K3s 集群
set -e
PROXY=http://192.168.10.190:7890
export http_proxy=$PROXY
export https_proxy=$PROXY
export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,.cluster.local,.svc,metadata
export KUBECONFIG=/home/raiden/.kube/config
DEPLOY=/home/raiden/k3s-deploy

# 命名空间
kubectl create namespace n8n --dry-run=client -o yaml | kubectl apply -f -

# 安装/升级 n8n。N8N_ENCRYPTION_KEY 已在 n8n-values.yaml 的 config.extraEnv 直接注入，
# 不再通过 --set secretRefs.env 传递（helm 升级时 secret 值易漂移导致 Mismatching encryption keys）。
helm upgrade --install n8n oci://ghcr.io/n8n-io/n8n-helm-chart/n8n \
  -n n8n -f "$DEPLOY/n8n-values.yaml"

echo "N8N_INSTALLED"