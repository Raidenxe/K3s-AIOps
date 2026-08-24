#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""K3s-AIOps 只读巡检·补查（依 .env.k3s）：ArgoCD App Sync/Health、argocd/ops 资源、端口连通"""
import os, paramiko, socket

env = {}
env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env.k3s")
for line in open(env_path, encoding="utf-8"):
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, _, v = line.partition("=")
    env[k.strip()] = v.strip().strip('"')

c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(env["SSH_HOST"], username=env["SSH_USER"], password=env["SSH_PASS"], timeout=20)
pre = "export KUBECONFIG=/home/raiden/.kube/config; "
def run(cmd, t=120):
    _, so, se = c.exec_command(pre + cmd, timeout=t)
    return so.read().decode(), se.read().decode()

checks = [
    ("ArgoCD 应用", "kubectl get applications -n argocd"),
    ("argocd pods", "kubectl get pods -n argocd 2>/dev/null | awk '{print $1,$3}'"),
    ("ops-nginx deploy", "kubectl get deploy -n ops ops-nginx"),
    ("ops-nginx image", "kubectl get deploy -n ops ops-nginx -o jsonpath='{.spec.template.spec.containers[0].image}' & echo"),
    ("headlamp svc", "kubectl get svc -n kube-system headlamp 2>/dev/null"),
    ("replicas(期望/就绪)", "kubectl get deploy -n ops ops-nginx -o jsonpath='{.spec.replicas}/{.status.readyReplicas}' & echo"),
]
for tag, cmd in checks:
    print("\n===== %s =====" % tag)
    out, err = run(cmd)
    print((out or err or "(空)").strip())

# 端口连通性（本机 → 195 NodePort）
print("\n===== 端口连通 =====")
for port in [30080, 30088, 30089, 30090, 30093]:
    s = socket.socket(); s.settimeout(3)
    try:
        s.connect(("192.168.10.195", port)); print(f":{port} OPEN")
    except Exception as e:
        print(f":{port} FAIL ({e})")
    finally:
        s.close()
c.close()