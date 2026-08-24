#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2-A：helm add argocd + 写 values + helm install (非阻塞)"""
import paramiko, time
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.10.195",username="raiden",password="<SSH_PASS>",timeout=20)
env=("export KUBECONFIG=/home/raiden/.kube/config; "
     "export http_proxy=http://192.168.10.190:7890; export https_proxy=http://192.168.10.190:7890; "
     "export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16; ")
def run(cmd,t=300):
    _,so,se=c.exec_command(env+cmd,timeout=t); return so.read().decode(),se.read().decode()

print("=== helm repo add argocd ===")
o,e=run("helm repo add argo https://argoproj.github.io/argo-helm 2>&1 | tail -3; helm repo update argo 2>&1 | tail -3")
print(o.strip(), e.strip() or "")

print("=== 写 argocd-values.yaml ===")
values="""server:
  nodeSelector: {node-role.kubernetes.io/control-plane: "true"}
  service:
    type: NodePort
    nodePortHttp: 30080
repoServer:
  nodeSelector: {node-role.kubernetes.io/control-plane: "true"}
applicationController:
  nodeSelector: {node-role.kubernetes.io/control-plane: "true"}
redis:
  nodeSelector: {node-role.kubernetes.io/control-plane: "true"}
dex:
  enabled: false
"""
sftp=c.open_sftp()
with sftp.open("/home/raiden/k3s-deploy/argocd-values.yaml","w") as f: f.write(values)
sftp.close()
print("ok")

print("=== create ns argocd + helm install ===")
o,e=run("kubectl create namespace argocd 2>&1 | tail -1; "
        "helm install argocd argo/argo-cd -n argocd -f /home/raiden/k3s-deploy/argocd-values.yaml --timeout 10m 2>&1 | tail -8", 400)
print(o.strip(), e.strip() or "")
c.close()
print("INSTALL-KICKED")