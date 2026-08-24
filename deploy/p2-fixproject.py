#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2-E: 修正 project-ops（去掉 sourceNamespaces），commit+push，触发根 App refresh 并等待子 App 同步"""
import paramiko, time
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.10.195",username="raiden",password="<SSH_PASS>",timeout=20)
env=("export KUBECONFIG=/home/raiden/.kube/config; export GIT_TERMINAL_PROMPT=0; "
     "export http_proxy=http://192.168.10.190:7890; export https_proxy=http://192.168.10.190:7890; "
     "export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16; ")
def run(cmd,t=90):
    _,so,se=c.exec_command(env+cmd,timeout=t); return so.read().decode(),se.read().decode()

# 用 sed 移除 sourceNamespaces 行
o,_=run("cd /tmp/k3stest && sed -i '/sourceNamespaces:/d' argocd/project-ops.yaml && "
        "git add -A && git commit -m 'fix(AppProject ops): drop sourceNamespaces to allow argocd-namespace child apps' 2>&1 | tail -2 && "
        "timeout 60 git push origin main 2>&1 | tail -4")
print(o.strip())

print("=== 触发根 App refresh+sync ===")
o,_=run("kubectl patch app k3s-gitops-root -n argocd --type merge "
        "-p '{\"metadata\":{\"annotations\":{\"argocd.argoproj.io/refresh\":\"normal\"}},\"operation\":{\"initiatedBy\":{\"username\":\"admin\"},\"sync\":{\"revision\":\"HEAD\",\"prune\":true}}}' 2>&1 | tail -2")
print(o.strip())

for i in range(24):
    o,_=run("kubectl get app -n argocd --no-headers 2>&1")
    if 'ops-nginx' in o:
        print("child app appeared"); break
    time.sleep(10)
print("=== apps ===")
o,_=run("kubectl get app -n argocd -o wide 2>&1")
print(o)
print("=== deployment ===")
o,_=run("kubectl get deploy ops-nginx -n ops -o wide 2>&1")
print(o)
c.close()