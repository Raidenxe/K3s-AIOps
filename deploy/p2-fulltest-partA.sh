#!/bin/bash
# 全流程测试 - Part A: ArgoCD 版本迭变 + Git 拉取失败安全回退 + n8n自助运维收敛 + 审计落Loki
export KUBECONFIG=/home/raiden/.kube/config
export GIT_TERMINAL_PROMPT=0
export http_proxy=http://192.168.10.190:7890 https_proxy=http://192.168.10.190:7890
export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16
cd /tmp/k3stest

echo "########## 全流程测试 A-1: ArgoCD GitOps 版本迭变（蓝绿终态收敛） ##########"
echo "-- 提交一个新版本变更 image: nginx:1.27 -> nginx:1.26 --"
git pull --rebase origin main >/dev/null 2>&1
sed -i 's#image: nginx:1.27#image: nginx:1.26#' apps/ops/ops-nginx/deployment.yaml
git add -A && git commit -m "e2e: version drift v1.26" 2>&1 | tail -1
timeout 60 git push origin main 2>&1 | tail -1
for i in $(seq 1 18); do
  img=$(kubectl get deploy ops-nginx -n ops -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null)
  [ "$img" = "nginx:1.26" ] && break; sleep 10
done
kubectl get deploy ops-nginx -n ops -o jsonpath='A-1 version: image={.spec.template.spec.containers[0].image} ready={.status.readyReplicas}/{.spec.replicas}{"\n"}'
kubectl get app ops-nginx -n argocd -o jsonpath='A-1 app: sync={.status.sync.status} health={.status.health.status}{"\n"}'

echo ""
echo "########## 全流程测试 A-2: Git 远程拉取失败 → 运行态安全回退 ##########"
echo "-- 临时把子App targetRevision 指向不存在的分支 badbranch --"
kubectl patch app ops-nginx -n argocd --type merge -p '{"spec":{"source":{"targetRevision":"badbranch"}}}' 2>&1
sleep 25
IMG=$(kubectl get deploy ops-nginx -n ops -o jsonpath='{.spec.template.spec.containers[0].image}')
READY=$(kubectl get deploy ops-nginx -n ops -o jsonpath='{.status.readyReplicas}/{.spec.replicas}')
echo "A-2 拉取失败后运行态: image=$IMG ready=$READY (应保持最后一次成功 nginx:1.26, 不被清空)"
kubectl get app ops-nginx -n argocd -o jsonpath='A-2 app: operationState={.status.operationState.phase} sync={.status.sync.status}{"\n"}'
echo "-- 恢复到 main 分支 --"
kubectl patch app ops-nginx -n argocd --type merge -p '{"spec":{"source":{"targetRevision":"main"}}}' 2>&1
for i in $(seq 1 15); do
  st=$(kubectl get app ops-nginx -n argocd -o jsonpath='{.status.sync.status}' 2>/dev/null)
  [ "$st" = "Synced" ] && break; sleep 10
done
kubectl get deploy ops-nginx -n ops -o jsonpath='A-2 restored: image={.spec.template.spec.containers[0].image} ready={.status.readyReplicas}/{.spec.replicas}{"\n"}'

echo ""
echo "########## 全流程测试 A-3: 收敛 nginx 回 1.27 (作为终态锚点) ##########"
git revert HEAD --no-edit 2>&1 | tail -1
timeout 60 git push origin main 2>&1 | tail -1
for i in $(seq 1 18); do
  img=$(kubectl get deploy ops-nginx -n ops -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null)
  [ "$img" = "nginx:1.27" ] && break; sleep 10
done
kubectl get deploy ops-nginx -n ops -o jsonpath='A-3 FINAL: image={.spec.template.spec.containers[0].image} ready={.status.readyReplicas}/{.spec.replicas}{"\n"}'
echo ""
echo "---------- Part A 完成 ----------"