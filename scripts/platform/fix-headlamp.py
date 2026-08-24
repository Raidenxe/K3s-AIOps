#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补位：应用修复后的 headlamp.yaml（删除不兼容的 -insecure 参数）并等待就绪"""
import os, time, paramiko
env = {}
for line in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env.k3s"), encoding="utf-8"):
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line: continue
    k,_,v = line.partition("="); env[k.strip()] = v.strip().strip('"')
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(env["SSH_HOST"], username=env["SSH_USER"], password=env["SSH_PASS"], timeout=20)
pre = "export KUBECONFIG=/home/raiden/.kube/config; "
def run(cmd, t=180):
    _,so,se = c.exec_command(pre+cmd, timeout=t); return so.read().decode(), se.read().decode()

local = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "configs", "manifests", "headlamp.yaml")
sftp = c.open_sftp(); sftp.put(local, "/home/raiden/k3s-deploy/headlamp.yaml"); sftp.close()
out, err = run("kubectl apply -f /home/raiden/k3s-deploy/headlamp.yaml")
print("apply:", (out or err).strip())
out, err = run("kubectl rollout status deploy/headlamp -n headlamp --timeout=120s")
print("rollout:", (out or err).strip())
time.sleep(5)
out, err = run("kubectl get pods -n headlamp -o wide | awk '{print $1,$3,$8}'")
print("pods:", (out or err).strip())
out, err = run("kubectl get svc -n headlamp -o jsonpath='{.items[0].spec.ports[0].nodePort}' & echo")
print("nodeport:", (out or err).strip())
c.close()