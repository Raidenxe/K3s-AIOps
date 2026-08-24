#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2-D: 等 ArgoCD 就绪；应用 AppProject ops + 注册公仓 + 应用根 Application"""
import paramiko, time
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.10.195",username="raiden",password="<SSH_PASS>",timeout=20)
env=("export KUBECONFIG=/home/raiden/.kube/config; "
     "export http_proxy=http://192.168.10.190:7890; export https_proxy=http://192.168.10.190:7890; "
     "export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16; ")
def run(cmd,t=120):
    _,so,se=c.exec_command(env+cmd,timeout=t); return so.read().decode(),se.read().decode()

print("=== 等待 ArgoCD controller/applicationset 就绪 ===")
for i in range(30):
    o,_=run("kubectl get pod -n argocd --no-headers 2>&1")
    bad=[l for l in o.splitlines() if ('controller' in l or 'applicationset' in l) and 'Running' not in l and '0/1' in l]
    if not bad:
        break
    print("round",i,"waiting..."); time.sleep(15)
o,_=run("kubectl get pod -n argocd --no-headers 2>&1")
print(o)

print("=== 清理旧 P1 busybox 测试 deployment ops/ops-nginx（便于 GitOps 干净接管） ===")
o,_=run("kubectl delete deploy ops-nginx -n ops --ignore-not-found=true 2>&1 | tail -2")
print(o.strip())

print("=== 应用 AppProject ops + 根 Application ===")
for f in ["project-ops.yaml","root/application.yaml"]:
    o,e=run("kubectl apply -f /tmp/k3stest/argocd/%s 2>&1 | tail -3" % f)
    print(o.strip(), e.strip() or "")

print("=== 取 instanceID 等待首次同步 ===")
time.sleep(12)
o,_=run("kubectl get app -n argocd 2>&1")
print(o)
o,_=run("kubectl get deployment ops-nginx -n ops -o wide 2>&1 || echo none")
print("--- ops deployment ---"); print(o.strip())
c.close()