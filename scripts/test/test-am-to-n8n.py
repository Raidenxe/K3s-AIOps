#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证 Alertmanager → n8n → GLM 全链路：
1) Alertmanager 就绪 + 配置含 n8n receiver
2) 通过 Alertmanager v2 API 推入一条测试告警（真实触发路径）
3) 查询 n8n 最新执行记录确认 GLM 分析发生"""
import paramiko
import time
import requests
import json

HOST = "192.168.10.195"; USER = "raiden"; PASSW = "<SSH_PASS>"
AM_EXT = "http://192.168.10.195:30093"
N8N_EXT = "http://192.168.10.195:30088"
EMAIL = "admin@k3s.local"; PASSWORD = "<N8N_PASSWORD>"
WF_ID = "9f7c3e2a-0000-4000-8000-0000000000a1"

c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(HOST, username=USER, password=PASSW, timeout=20)
env = "export KUBECONFIG=/home/raiden/.kube/config; "

# 1. 检查 Alertmanager 就绪
def run(cmd, t=60):
    _, so, _ = c.exec_command(env + cmd, timeout=t)
    return so.read().decode()

print("=== [1] Alertmanager 就绪/配置 ===")
ready = False
for i in range(30):
    out = run("kubectl get pods -n monitoring -l app.kubernetes.io/name=alertmanager -o jsonpath='{.items[*].status.phase}'")
    if out.strip() == "Running":
        ready = True
        print("AM running round", i); break
    time.sleep(8)
out = run("kubectl get secret -n monitoring -o name | grep -i alertmanager | head -3")
print("AM secret:", out)
# 读取配置校验含 n8n
out = run("SECRET=$(kubectl get secret -n monitoring -l app.kubernetes.io/name=alertmanager -o jsonpath='{.items[0].metadata.name}'); kubectl get secret -n monitoring $SECRET -o jsonpath='{.data.alertmanager\\.yaml}' | base64 -d | grep -A3 'n8n-alert-analyze' | head -12")
print("config receiver:\n", out)

# 2. 推送测试告警到 Alertmanager v2 API
print("\n=== [2] 推送告警到 Alertmanager ===")
alert = {
    "labels": {"alertname": "TestHighCPU", "namespace": "monitoring",
               "severity": "warning", "instance": "192.168.10.195:9090"},
    "annotations": {"summary": "High CPU usage detected",
                    "description": "CPU usage on monitoring node is above 90% for 5 minutes, indicating a potential bottleneck."},
    "startsAt": "2026-08-24T13:50:00.000Z"
}
try:
    r = requests.post(f"{AM_EXT}/api/v2/alerts", json=[alert], timeout=20)
    print("alert ingest:", r.status_code, r.text[:200])
except Exception as e:
    print("AM api error:", e)

# 3. 等 Alertmanager 处理并转发到 n8n，查询最新执行
print("\n=== [3] 查询 n8n 最新执行 ===")
time.sleep(20)
s = requests.Session()
s.post(f"{N8N_EXT}/rest/login", json={"emailOrLdapLoginId": EMAIL, "password": PASSWORD}, timeout=30)
r = s.get(f"{N8N_EXT}/rest/executions", params={"filter": json.dumps({"workflowId": WF_ID}), "limit": 3}, timeout=30)
try:
    res = r.json().get("data", {}).get("results", [])
    for ex in res[:3]:
        print("exec:", ex.get("id"), "| status:", ex.get("status"), "| startedAt:", ex.get("startedAt"))
except Exception:
    print("exec raw:", r.text[:300])

# 4. 直连 n8n 最新执行的 GLM 输出（读取最新一次执行正文摘要）
print("\n=== [4] 最近一次执行 GLM 输出（摘要） ===")
try:
    er = s.get(f"{N8N_EXT}/rest/executions/{res[0]['id']}", timeout=30)
    ed = er.json().get("data", {})
    raw = ed.get("data", {})
    if isinstance(raw, str):
        raw = json.loads(raw)
    runData = None
    if isinstance(raw, dict):
        runData = raw.get("resultData", {}).get("runData", {})
    elif isinstance(raw, list):
        for el in raw:
            if isinstance(el, dict) and "GLM智能分析" in el:
                runData = el; break
    if runData:
        for gl in runData.get("GLM智能分析", []):
            mains = (gl.get("data") or {}).get("main", []) if isinstance(gl.get("data"), dict) else []
            for item in mains:
                j = item.get("json", {})
                content = (j.get("choices") or [{}])[0].get("message", {}).get("content", "")
                print("GLM content:", content[:800])
except Exception as e:
    print("无法读取执行详情:", e)

c.close()