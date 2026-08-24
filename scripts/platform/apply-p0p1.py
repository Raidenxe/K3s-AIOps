#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0+P1 落地编排脚本（在 Windows 本机运行，通过 SSH 操作 server 195）：
  [1] 开启 K3s API Audit Logging（写 config.yaml + 拷审计策略 + 重启 k3s server）
  [2] Promtail 增加审计日志采集并入 Loki（helm 升级 promtail）
  [3] 部署 Headlamp（kubectl apply）
  [4] 升级 n8n（新增 PROM_URL/LOKI_URL 环境变量）
  [5] 上传并 import/激活 增强根因分析工作流
  [6] 测试：info 跳过邮件；critical 触发查询->分析->邮件
注意：
  - 步骤 [1] 会重启控制面 k3s（约几十秒，期间 API 不可用，属预期）。
  - 步骤 [1][2] 可单独执行（传参 step=1 或 step=2 ...），避免每次全量重跑。
"""
import sys, time, json, io, paramiko, requests

HOST = "192.168.10.195"; USER = "raiden"; PASSW = "<SSH_PASS>"
EMAIL = "admin@k3s.local"; PASSWORD = "<N8N_PASSWORD>"
WF_ID = "9f7c3e2a-0000-4000-8000-0000000000a1"
EXT = "http://192.168.10.195:30088"
DP = r"d:\马哥教育\k3s"
REMOTE_JSON = "/home/raiden/k3s-deploy/n8n-alert-flow-enhanced.json"
REMOTE_POLICY_TMP = "/home/raiden/k3s-deploy/audit-policy.yaml"
REMOTE_POLICY = "/etc/rancher/k3s/k3s-audit-policy.yaml"
AUDIT_LOG = "/var/log/kubernetes/audit/audit.log"
SUDO = "echo %s | sudo -S -p '' " % PASSW

WANT = sys.argv[1] if len(sys.argv) > 1 else "all"

c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(HOST, username=USER, password=PASSW, timeout=20)
env = ("export KUBECONFIG=/home/raiden/.kube/config; "
       "export http_proxy=http://192.168.10.190:7890; export https_proxy=http://192.168.10.190:7890; "
       "export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16; ")

def run(cmd, t=600):
    _, so, se = c.exec_command(env + cmd, timeout=t)
    return so.read().decode(), se.read().decode()

def sftp_put(local, remote):
    sftp = c.open_sftp(); sftp.put(local, remote); sftp.close()

# ---------- [1] Audit Logging ----------
def step_audit():
    print("=== [1] 开启 K3s API Audit Logging ===")
    # 先传到 home，再 sudo 安装到 /etc/rancher/k3s（该目录 raiden 无写权限）
    sftp_put(DP + r"\configs\manifests\audit-policy.yaml", REMOTE_POLICY_TMP)
    # 追加 k3s 配置：本地生成 args 段→上传→sudo 幂等追加（避免 bash -c 内 $CONF 不可见问题）
    args = (
        "kube-apiserver-arg:\n"
        "  - audit-log-path=%s\n"
        "  - audit-log-maxsize=100\n"
        "  - audit-log-maxbackup=5\n"
        "  - audit-policy-file=%s\n" % (AUDIT_LOG, REMOTE_POLICY)
    )
    import io
    a = c.open_sftp(); a.open("/home/raiden/k3s-deploy/audit-args.txt", "w").write(args); a.close()
    add = (
        "%ssudo install -m 0644 %s %s; "
        "%ssudo bash -c 'touch /etc/rancher/k3s/config.yaml && "
        "grep -q audit-policy-file /etc/rancher/k3s/config.yaml || "
        "cat /home/raiden/k3s-deploy/audit-args.txt >> /etc/rancher/k3s/config.yaml'; "
        "%ssudo mkdir -p /var/log/kubernetes/audit; "
        "%ssudo systemctl restart k3s; %ssudo systemctl is-active k3s"
    ) % (SUDO, REMOTE_POLICY_TMP, REMOTE_POLICY, SUDO, SUDO, SUDO, SUDO)
    out, err = run(add, 300)
    print("config+restart:", out.strip(), err.strip())
    time.sleep(15)
    out, _ = run("%ssudo cat /var/log/kubernetes/audit/audit.log 2>/dev/null | tail -n 3 | head -c 600" % SUDO)
    print("audit.log 采样:", (out or "（日志尚未生成，确认 audit-policy-file 语法正确）").strip()[:600])

# ---------- [2] Promtail 采集审计日志 ----------
def step_promtail():
    print("=== [2] Promtail 增加审计日志采集 ===")
    # 直接上传修正后的 promtail-values.yaml（含 kube-audit 采集与 hostPath 挂载），再升级
    sftp_put(DP + r"\configs\promtail\promtail-values.yaml", "/home/raiden/k3s-deploy/promtail-values.yaml")
    out, err = run("helm upgrade --install promtail grafana/promtail -n monitoring -f /home/raiden/k3s-deploy/promtail-values.yaml 2>&1 | tail -3", 400)
    print(out.strip(), err.strip())
    time.sleep(20)
    out, _ = run("P=$(kubectl get pod -n monitoring -l app.kubernetes.io/name=promtail -o jsonpath='{.items[0].metadata.name}'); kubectl logs -n monitoring $P 2>&1 | grep -iE 'kube-audit|error' | tail -5")
    print("promtail:", (out or "（未见 kube-audit 相关日志，请单独确认采集 job）").strip()[:400])

# ---------- [3] Headlamp ----------
def step_headlamp():
    print("=== [3] 部署 Headlamp ===")
    sftp_put(DP + r"\configs\manifests\headlamp.yaml", "/home/raiden/k3s-deploy/headlamp.yaml")
    out, err = run("kubectl apply -f /home/raiden/k3s-deploy/headlamp.yaml", 180)
    print(out.strip(), err.strip())
    time.sleep(10)
    out, _ = run("kubectl rollout status deploy/headlamp -n headlamp --timeout=120s 2>&1; kubectl get svc -n headlamp headlamp -o jsonpath='{.spec.ports[0].nodePort}'")
    print("headlamp NodePort:", out.strip())

# ---------- [4] n8n env ----------
def step_n8n_env():
    print("=== [4] 升级 n8n（PROM_URL/LOKI_URL） ===")
    sftp_put(DP + r"\configs\n8n\n8n-values.yaml", "/home/raiden/k3s-deploy/n8n-values.yaml")
    out, _ = run("helm upgrade --install n8n oci://ghcr.io/n8n-io/n8n-helm-chart/n8n -n n8n -f /home/raiden/k3s-deploy/n8n-values.yaml 2>&1 | tail -3", 400)
    print(out.strip())
    for i in range(40):
        o = run("POD=$(kubectl get pod -n n8n -o jsonpath='{.items[0].metadata.name}'); kubectl exec -n n8n $POD -- printenv PROM_URL LOKI_URL 2>/dev/null")[0]
        if "kube-prometheus-stack" in o:
            print("ready round", i, "|", " ".join(o.split())); break
        time.sleep(10)

# ---------- [5] import/激活 增强工作流 ----------
def step_flow():
    print("=== [5] import + 激活 增强工作流 ===")
    sftp_put(DP + r"\n8n-alert-flow-enhanced.json", REMOTE_JSON)
    out, err = run("POD=$(kubectl get pod -n n8n -o jsonpath='{.items[0].metadata.name}'); "
                   "kubectl cp %s n8n/$POD:/tmp/flow.json; "
                   "kubectl exec -n n8n $POD -- n8n import:workflow --input=/tmp/flow.json 2>&1 | grep -iE 'import|workflow|success' | tail -4" % REMOTE_JSON)
    print(out.strip(), err.strip() or "")
    s = requests.Session()
    s.post(f"{EXT}/rest/login", json={"emailOrLdapLoginId": EMAIL, "password": PASSWORD}, timeout=30)
    wf = s.get(f"{EXT}/rest/workflows/{WF_ID}", timeout=30).json().get("data", {})
    vid = wf.get("versionId")
    print("节点:", [n.get("name") for n in wf.get("nodes", [])])
    r = s.post(f"{EXT}/rest/workflows/{WF_ID}/activate", json={"versionId": vid}, timeout=60)
    print("activate:", r.status_code, "| active:", r.json().get("data", {}).get("active"))
    time.sleep(5)
    return s

# ---------- [6] 测试 ----------
def fire(name, severity, ns):
    return {"version": "4", "status": "firing",
            "groupLabels": {"alertname": name},
            "commonLabels": {"alertname": name, "namespace": ns, "severity": severity},
            "commonAnnotations": {"summary": name + " 摘要", "description": name + " 描述信息"},
            "alerts": [{"status": "firing",
                        "labels": {"alertname": name, "namespace": ns, "severity": severity},
                        "annotations": {"summary": name + " 摘要", "description": name + " 描述信息"},
                        "startsAt": "2026-08-24T12:00:00Z", "endsAt": "0001-01-01T00:00:00Z"}],
            "externalURL": "http://192.168.10.195:30093"}

def test_flow(s):
    print("=== [6] 测试 ===")
    rr = s.post(f"{EXT}/webhook/alertmanager", json=fire("TestInfoAlert", "info", "monitoring"), timeout=120)
    print("info webhook:", rr.status_code, "(预期 info 不发邮件)")
    rr = s.post(f"{EXT}/webhook/alertmanager", json=fire("TestCriticalRootCause", "critical", "monitoring"), timeout=240)
    print("critical webhook:", rr.status_code, "(预期触发 查询上下文->GLM->邮件)")

if WANT in ("all", "audit"):       step_audit()
if WANT in ("all", "promtail"):    step_promtail()
if WANT in ("all", "headlamp"):    step_headlamp()
if WANT in ("all", "n8n"):         step_n8n_env()
if WANT in ("all", "flow"):        s = step_flow(); test_flow(s)
elif WANT == "all":
    # all 兜底：headlamp/n8n/flow 依次执行
    step_headlamp(); step_n8n_env(); s = step_flow(); test_flow(s)

c.close()
print("DONE")