#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""触发扩缩容 webhook 到 5 并复核 replicas，抓取 n8n 执行明细定位 body。"""
import time, json, paramiko, requests

HOST="192.168.10.195"; USER="raiden"; PASSW="<SSH_PASS>"
EMAIL="admin@k3s.local"; PASSWORD="<N8N_PASSWORD>"
WF_ID="9f7c3e2a-0000-4000-8000-0000000000d1"
EXT="http://192.168.10.195:30088"
TEST_NS="ops"; TEST_DEP="ops-nginx"

c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(HOST, username=USER, password=PASSW, timeout=20)
env="export KUBECONFIG=/home/raiden/.kube/config; export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16; "
def srun(cmd,t=120):
    _,so,se=c.exec_command(env+cmd,timeout=t); return so.read().decode(),se.read().decode()

s=requests.Session(); s.post(f"{EXT}/rest/login",json={"emailOrLdapLoginId":EMAIL,"password":PASSWORD},timeout=30)
payload={"namespace":TEST_NS,"deployment":TEST_DEP,"replicas":5,"operator":"probe"}
print("== ensure 1 ==")
srun(f"kubectl scale deploy {TEST_DEP} -n {TEST_NS} --replicas=1")
time.sleep(2)
o,_=srun(f"kubectl get deploy {TEST_DEP} -n {TEST_NS} -o jsonpath={{.spec.replicas}}"); print("before:",o.strip())
print("== webhook ->5 ==")
rr=s.post(f"{EXT}/webhook/ops/scale",json=payload,timeout=120)
print("resp:",rr.text[:600])
time.sleep(6)
o,_=srun(f"kubectl get deploy {TEST_DEP} -n {TEST_NS} -o jsonpath={{.spec.replicas}}")
print("AFTER spec.replicas:",o.strip())
import subprocess
c.close()
print("DONE")