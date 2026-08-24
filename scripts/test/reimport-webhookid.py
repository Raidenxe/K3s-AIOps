#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""1) 上传含 webhookId 的工作流 JSON 并import(upsert) 
2) 重启 n8n 让 webhook 注册
3) login → 用 versionId 激活 → 验证 webhook+GLM"""
import paramiko
import time
import requests
import json

HOST = "192.168.10.195"
USER = "raiden"
PASSW = "<SSH_PASS>"
EMAIL = "admin@k3s.local"
PASSWORD = "<N8N_PASSWORD>"
WF_ID = "9f7c3e2a-0000-4000-8000-0000000000a1"
EXT = "http://192.168.10.195:30088"
LOCAL_JSON = r"d:\马哥教育\k3s\configs\flows\n8n-alert-flow.json"
REMOTE_JSON = "/home/raiden/k3s-deploy/n8n-alert-flow.json"

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(HOST, username=USER, password=PASSW, timeout=20)

env = (
    "export KUBECONFIG=/home/raiden/.kube/config; "
    "export http_proxy=http://192.168.10.190:7890; export https_proxy=http://192.168.10.190:7890; "
    "export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16; "
)


def run(cmd, timeout=120):
    stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
    return stdout.read().decode(), stderr.read().decode()


# 1. 上传 + 导入
print("=== [1] 上传 + import ===")
sftp = client.open_sftp()
sftp.put(LOCAL_JSON, REMOTE_JSON)
sftp.close()
cmd = env + (
    "POD=$(kubectl get pod -n n8n -o jsonpath='{.items[0].metadata.name}'); "
    "kubectl cp %s n8n/$POD:/tmp/alert-flow.json; "
    "kubectl exec -n n8n $POD -- n8n import:workflow --input=/tmp/alert-flow.json 2>&1 | tail -10"
) % REMOTE_JSON
out, err = run(cmd)
print(out)

# 2. 重启注册 webhook
print("=== [2] 重启 n8n ===")
cmd = env + (
    "POD=$(kubectl get pod -n n8n -o jsonpath='{.items[0].metadata.name}'); "
    "kubectl delete pod -n n8n $POD; "
    "kubectl rollout status deployment/n8n-main -n n8n --timeout=300s"
)
out, err = run(cmd, timeout=400)
print(out)
ready = False
for i in range(40):
    cmd = env + (
        "POD=$(kubectl get pod -n n8n -o jsonpath='{.items[0].metadata.name}'); "
        "kubectl exec -n n8n $POD -- sh -c \"wget -qO- --timeout=4 http://127.0.0.1:5678/healthz\" 2>/dev/null"
    )
    out, err = run(cmd, timeout=30)
    if out.strip():
        ready = True
        print("ready round", i)
        break
    time.sleep(10)
time.sleep(4)

# 3. login + 确认 webhookId + 激活
print("=== [3] login → 激活(versionId) ===")
s = requests.Session()
s.post(f"{EXT}/rest/login", json={"emailOrLdapLoginId": EMAIL, "password": PASSWORD}, timeout=30)
r = s.get(f"{EXT}/rest/workflows/{WF_ID}", timeout=30)
wf = r.json().get("data", {})
vid = wf.get("versionId")
hooks = [n.get("webhookId") for n in wf.get("nodes", []) if "webhook" in n.get("type", "")]
print("versionId:", vid, "| webhookIds:", hooks, "| active:", wf.get("active"))
if not hooks or hooks == [None]:
    print("!! webhookId 仍为空")
    raise SystemExit("webhookId 未生效")
r = s.post(f"{EXT}/rest/workflows/{WF_ID}/activate", json={"versionId": vid}, timeout=60)
print("activate:", r.status_code, "| active:", r.json().get("data", {}).get("active") if r.status_code == 200 else r.text[:200])
time.sleep(8)

# 4. webhook + GLM
print("=== [4] webhook + GLM ===")
payload = {
    "version": "4", "status": "firing",
    "groupLabels": {"alertname": "KubePodCrashLooping"},
    "commonLabels": {"alertname": "KubePodCrashLooping", "namespace": "monitoring", "severity": "critical"},
    "commonAnnotations": {"summary": "Pod 反复崩溃", "description": "prometheus-app-0 处于 CrashLoopBackOff，反复崩溃重启"},
    "alerts": [
        {"status": "firing",
         "labels": {"alertname": "KubePodCrashLooping", "namespace": "monitoring", "pod": "prometheus-app-0", "severity": "critical"},
         "annotations": {"summary": "Pod 反复崩溃", "description": "prometheus-app-0 多次崩溃重启，处于 CrashLoopBackOff 状态，请立即排查"},
         "startsAt": "2026-08-24T10:00:00.000Z", "endsAt": "0001-01-01T00:00:00.000Z"}
    ],
    "externalURL": "http://192.168.10.195:30093",
}
try:
    r = s.post(f"{EXT}/webhook/alertmanager", json=payload, timeout=200)
    print("webhook:", r.status_code)
    print("body:", r.text[:3000])
except requests.exceptions.ReadTimeout:
    print("webhook 超时（onReceived 异步）")

# 5. 执行记录
print("=== [5] 执行记录 ===")
time.sleep(6)
r = s.get(f"{EXT}/rest/executions", params={"filter": json.dumps({"workflowId": WF_ID}), "limit": 5}, timeout=30)
try:
    j = r.json()
    data = j.get("data", {})
    results = data.get("results", []) if isinstance(data, dict) else data
    for ex in results[:5]:
        print("exec:", ex.get("id"), "| status:", ex.get("status"), "| finished:", ex.get("finished"))
except Exception:
    print("exec raw:", r.text[:300])

# 6. 日志
print("=== [6] 日志 ===")
cmd = env + (
    "POD=$(kubectl get pod -n n8n -o jsonpath='{.items[0].metadata.name}'); "
    "kubectl logs -n n8n $POD --since=120s 2>&1 | grep -iE 'webhook|activat|execut|error' | tail -20"
)
out, err = run(cmd)
print(out)

client.close()