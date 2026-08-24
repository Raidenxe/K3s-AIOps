#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import paramiko, time, json
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.10.195",username="raiden",password="<SSH_PASS>",timeout=20)
env="export KUBECONFIG=/home/raiden/.kube/config; "
def run(cmd,t=90):
    _,so,se=c.exec_command(env+cmd,timeout=t); return so.read().decode(),se.read().decode()

# 用 json CEL merge patch 移除 ops project 的 sourceNamespaces
# 先取当前 spec：需要清空 sourceNamespaces 数组
o,e=run("kubectl patch appproject ops -n argocd --type json -p='[{\"op\":\"remove\",\"path\":\"/spec/sourceNamespaces\"}]' 2>&1")
print("patch:", o.strip(), e.strip() or "")
o,_=run("kubectl get appproject ops -n argocd -o jsonpath='{.spec.sourceNamespaces}{\"\\n\"}' 2>&1")
print("sourceNamespaces now:", o.strip() or "(empty)")

# 同时修正 git 里 project-ops.yaml 的不合法 clusterResourceWhitelist，并归于根 App 可管路径由 argocd/ 错误——不移除即先固化到 argocd/apps 由根 App 托管
# 简化：把 project-ops 放到 argocd/apps 下由 root 管理，避免再漂移
o,_=run("cd /tmp/k3stest && git show HEAD:argocd/project-ops.yaml > /dev/null 2>&1 && echo exists")
print("project-ops tracked:", o.strip())

print("=== 触发根 App 强制 sync ===")
o,_=run("kubectl patch app k3s-gitops-root -n argocd --type merge "
        "-p '{\"metadata\":{\"annotations\":{\"argocd.argoproj.io/refresh\":\"normal\"}},\"operation\":{\"sync\":{\"revision\":\"HEAD\",\"prune\":true}}}' 2>&1")
print(o.strip())

for i in range(18):
    o,_=run("kubectl get app -n argocd --no-headers 2>&1")
    if 'ops-nginx' in o:
        print(f"[{i*10}s] child app ops-nginx appeared"); break
    time.sleep(10)
print("=== apps ===")
o,_=run("kubectl get app -n argocd -o wide 2>&1")
print(o)
print("=== ops-nginx deployment ===")
o,_=run("kubectl get deploy ops-nginx -n ops -o wide 2>&1")
print(o)
c.close()