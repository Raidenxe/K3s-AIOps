#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import paramiko, time
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.10.195",username="raiden",password="<SSH_PASS>",timeout=20)
env="export KUBECONFIG=/home/raiden/.kube/config; "
def run(cmd,t=90):
    _,so,se=c.exec_command(env+cmd,timeout=t); return so.read().decode(),se.read().decode()
print("=== 手离拉偏 replicas 2 -> 1 ===")
o,_=run("kubectl scale deploy ops-nginx -n ops --replicas=1 2>&1")
print(o.strip())
time.sleep(5)
o,_=run("kubectl get deploy ops-nginx -n ops -o jsonpath='replicas={.spec.replicas} ready={.status.readyReplicas}{\"\\n\"}'")
print("after drift:", o.strip())
print("等待 ArgoCD self-heal 拉回 2...")
for i in range(24):
    o,_=run("kubectl get deploy ops-nginx -n ops -o jsonpath='{.spec.replicas}' 2>&1")
    if o.strip()=="2":
        print(f"[{i*10}s] self-healed -> spec.replicas=2"); break
    time.sleep(10)
o,_=run("kubectl get deploy ops-nginx -n ops -o jsonpath='spec={.spec.replicas} ready={.status.readyReplicas}/{.status.replicas}{\"\\n\"}' 2>&1")
print("final:", o.strip())
# app sync state
o,_=run("kubectl get app ops-nginx -n argocd -o jsonpath='phase={.status.sync.status} health={.status.health.status} opState={.status.operationState.phase}{\"\\n\"}' 2>&1")
print("app:", o.strip())
c.close()