#!/bin/bash
export KUBECONFIG=/home/raiden/.kube/config
export GIT_TERMINAL_PROMPT=0
export http_proxy=http://192.168.10.190:7890 https_proxy=http://192.168.10.190:7890
export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16
cd /tmp/k3stest

echo "==== hidden evidence: 是否有显式 repository/cluster secret ===="
kubectl get secret -n argocd -l argocd.argoproj.io/secret-type=repository -o name 2>&1
kubectl get secret -n argocd -l argocd.argoproj.io/secret-type=cluster -o name 2>&1
echo "(空=内联仓库+内置kubeconfig, App已能从gitee渲染即仓库可用)"

echo ""
echo "==== [8] 回滚演练：升级 nginx 1.27 -> 1.26 (rev2) ===="
git pull --rebase origin main >/dev/null 2>&1
sed -i 's#image: nginx:1.27#image: nginx:1.26#' apps/ops/ops-nginx/deployment.yaml
git add -A && git commit -m "demo: bump nginx to 1.26 (for rollback test)" 2>&1 | tail -1
timeout 60 git push origin main 2>&1 | tail -2
echo "等待 auto-sync 应用 1.26 ..."
for i in $(seq 1 18); do
  img=$(kubectl get deploy ops-nginx -n ops -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null)
  [ "$img" = "nginx:1.26" ] && { echo "已升级到 $img"; break; }
  sleep 10
done
kubectl get deploy ops-nginx -n ops -o jsonpath='image={.spec.template.spec.containers[0].image} ready={.status.readyReplicas}/{.spec.replicas}{"\n"}'

echo ""
echo "==== [8] 回滚：git revert 回 1.27 ===="
git revert HEAD --no-edit 2>&1 | tail -1
timeout 60 git push origin main 2>&1 | tail -2
echo "等待 ArgoCD 收敛回 nginx:1.27 ..."
for i in $(seq 1 18); do
  img=$(kubectl get deploy ops-nginx -n ops -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null)
  [ "$img" = "nginx:1.27" ] && { echo "已回滚到 $img"; break; }
  sleep 10
done
kubectl get deploy ops-nginx -n ops -o jsonpath='FINAL image={.spec.template.spec.containers[0].image} ready={.status.readyReplicas}/{.spec.replicas}{"\n"}'

echo ""
echo "==== App 终态 ===="
kubectl get app -n argocd -o wide 2>&1