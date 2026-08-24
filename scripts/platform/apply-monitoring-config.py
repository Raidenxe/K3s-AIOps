#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""应用 Alertmanager → n8n webhook 配置并验证。"""
import paramiko
import time

HOST = "192.168.10.195"; USER = "raiden"; PASSW = "<SSH_PASS>"
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(HOST, username=USER, password=PASSW, timeout=20)
env = ("export KUBECONFIG=/home/raiden/.kube/config; "
       "export http_proxy=http://192.168.10.190:7890; export https_proxy=http://192.168.10.190:7890; "
       "export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16; ")

sftp = c.open_sftp()
sftp.put(r"d:\马哥教育\k3s\configs\monitoring\kube-prometheus-stack-values.yaml", "/home/raiden/k3s-deploy/kube-prometheus-stack-values.yaml")
sftp.close()
print("uploaded values")

# helm upgrade
print("=== helm upgrade kube-prometheus-stack ===")
_, so, _ = c.exec_command(env + "helm upgrade kube-prometheus-stack prometheus-community/kube-prometheus-stack -n monitoring -f /home/raiden/k3s-deploy/kube-prometheus-stack-values.yaml 2>&1 | tail -20", timeout=600)
print(so.read().decode())

# 触发 Alertmanager 重载（secret 变更后 reload）
print("=== reload Alertmanager ===")
_, so, _ = c.exec_command(env + "kubectl -n monitoring rollout restart statefulset/alertmanager-kube-prometheus-stack-alertmanager 2>&1 | tail -5", timeout=120)
print(so.read().decode())
time.sleep(5)

# 查看路径
_, so, _ = c.exec_command(env + "kubectl get statefulset -n monitoring -l app.kubernetes.io/name=alertmanager -o name", timeout=60)
print("sts:", so.read().decode())
c.close()