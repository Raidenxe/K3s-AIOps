#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""K3s-AIOps 只读巡检脚本（本机运行，SSH 登 195）。
  按 .env.k3s 注入凭据，只做读操作，检查各层组件运行状态。
用法: python inspect-remote.py [--full]
"""
import sys, os, paramiko

# 读取本地 env 凭据文件（不入库）
env = {}
env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env.k3s")
for line in open(env_path, encoding="utf-8"):
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, _, v = line.partition("=")
    env[k.strip()] = v.strip().strip('"')

HOST = env.get("SSH_HOST", "192.168.10.195")
USER = env.get("SSH_USER", "raiden")
PASSW = env.get("SSH_PASS", "")

c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(HOST, username=USER, password=PASSW, timeout=20)

env_pre = ("export KUBECONFIG=/home/raiden/.kube/config; "
           "export http_proxy=http://192.168.10.190:7890; export https_proxy=http://192.168.10.190:7890; "
           "export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16; ")

def run(cmd, t=120):
    _, so, se = c.exec_command(env_pre + cmd, timeout=t)
    return so.read().decode(), se.read().decode()

checks = [
    ("节点", "kubectl get nodes -o wide", False),
    ("安装组件(helm)", "helm ls -A 2>/dev/null | awk '{print $1,$8,$9}' | head -20", False),
    ("monitoring pods", "kubectl get pods -n monitoring -o wide 2>/dev/null | awk '{print $1,$3,$8}'", False),
    ("n8n pods", "kubectl get pods -n n8n -o wide 2>/dev/null | awk '{print $1,$3,$8}'", False),
    ("gitops/argocd pods", "kubectl get pods -n gitops -o wide 2>/dev/null | awk '{print $1,$3,$8}'", False),
    ("ops pods", "kubectl get pods -n ops -o wide 2>/dev/null | awk '{print $1,$3,$8}'", False),
    ("ArgoCD 应用", "kubectl get applications -n argocd -o wide 2>/dev/null | awk '{print $1,$6,$7}'", False),
    ("NodePort 端口", "kubectl get svc -A 2>/dev/null | grep -E 'NodePort|LoadBalancer' | awk '{print $1,$2,$5,$6}' | grep -E '3008|3009|3008|http|alertmanager|argocd' | head -20", False),
]

for tag, cmd, is_full in checks:
    print("\n===== %s =====" % tag)
    out, err = run(cmd)
    print((out or err or "(空/无输出)").strip())

c.close()
print("\n巡检完成。")