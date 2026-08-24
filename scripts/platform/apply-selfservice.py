#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P1-2 自助运维（扩缩容）跑通脚本：
  [1] 应用 ops-bot SA + token Secret
  [2] 取 ops-bot token 与 apiserver ClusterIP，写入本地 n8n-values.yaml 并上传
  [3] helm upgrade n8n（注入 OPS_SA_TOKEN / KUBE_API）
  [4] 上传 + import + 激活 ops-scale-flow
  [5] 创建测试 Deployment（busybox），触发扩缩容 1->3
  [6] 用 kubectl 复核 replicas，输出结果
"""
import sys, time, json, re, paramiko, requests

HOST="192.168.10.195"; USER="raiden"; PASSW="<SSH_PASS>"
EMAIL="admin@k3s.local"; PASSWORD="<N8N_PASSWORD>"
WF_ID="9f7c3e2a-0000-4000-8000-0000000000d1"
EXT="http://192.168.10.195:30088"
DP=r"d:\马哥教育\k3s"
LOCAL_VALUES=DP + r"\configs\n8n\n8n-values.yaml"
LOCAL_FLOW=DP + r"\configs\flows\ops-scale-flow.json"
REMOTE_FLOW="/home/raiden/k3s-deploy/ops-scale-flow.json"
TEST_NS="ops"; TEST_DEP="ops-nginx"; TEST_IMG="busybox:1.36"

c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(HOST, username=USER, password=PASSW, timeout=20)
env=("export KUBECONFIG=/home/raiden/.kube/config; "
     "export http_proxy=http://192.168.10.190:7890; export https_proxy=http://192.168.10.190:7890; "
     "export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16; ")
def run(cmd,t=600):
    _,so,se=c.exec_command(env+cmd,timeout=t); return so.read().decode(),se.read().decode()
def sftp_put(local,remote):
    s=c.open_sftp(); s.put(local,remote); s.close()

print("=== [1] 应用 ops-bot SA + token ===")
sftp_put(DP+r"\configs\manifests\ops-bot-sa.yaml","/home/raiden/k3s-deploy/ops-bot-sa.yaml")
o,e=run("kubectl apply -f /home/raiden/k3s-deploy/ops-bot-sa.yaml"); print(o.strip(),e.strip() or "")

print("=== [2] 取 token + apiserver ip，注入 n8n values ===")
tok,_=run("kubectl get secret ops-bot-token -n ops -o jsonpath='{.data.token}' | base64 -d",120)
tok=tok.strip()
ip,_=run("kubectl get svc kubernetes -o jsonpath='{.spec.clusterIP}'"); ip=ip.strip()
kube_api=f"https://{ip}:6443"
print("KUBE_API:",kube_api,"| token len:",len(tok))
with open(LOCAL_VALUES,"r",encoding="utf-8") as f: txt=f.read()
def ensure_env(key,val):
    global txt
    if f"name: {key}" in txt:
        txt=re.sub(r"(?ms)(- name: %s\s*\n\s*value: ).*" % key, lambda m: m.group(1)+'"'+val+'"', txt, count=1)
    else:
        anchor="      value: \"http://loki-gateway.monitoring:80\"\n"
        assert anchor in txt, "未找到 LOKI_URL 锚点"
        txt=txt.replace(anchor, anchor+f"    - name: {key}\n      value: \"{val}\"\n")
ensure_env("OPS_SA_TOKEN", tok)
ensure_env("KUBE_API", kube_api)
with open(LOCAL_VALUES,"w",encoding="utf-8") as f: f.write(txt)
sftp_put(LOCAL_VALUES,"/home/raiden/k3s-deploy/n8n-values.yaml")

print("=== [3] helm upgrade n8n ===")
o,e=run("helm upgrade --install n8n oci://ghcr.io/n8n-io/n8n-helm-chart/n8n -n n8n -f /home/raiden/k3s-deploy/n8n-values.yaml 2>&1 | tail -3",400)
print(o.strip(),e.strip() or "")
for i in range(40):
    oo=run("POD=$(kubectl get pod -n n8n -o jsonpath='{.items[0].metadata.name}'); kubectl exec -n n8n $POD -- printenv OPS_SA_TOKEN 2>/dev/null")[0]
    if oo.strip():
        print("ready round",i,"| OPS_SA_TOKEN 已注入"); break
    time.sleep(10)

print("=== [4] import + 激活 扩缩容工作流 ===")
sftp_put(LOCAL_FLOW,REMOTE_FLOW)
o,e=run("POD=$(kubectl get pod -n n8n -o jsonpath='{.items[0].metadata.name}'); "
        "kubectl cp %s n8n/$POD:/tmp/scale.json; "
        "kubectl exec -n n8n $POD -- n8n import:workflow --input=/tmp/scale.json 2>&1 | grep -iE 'import|workflow|success' | tail -3" % REMOTE_FLOW)
print(o.strip(),e.strip() or "")
s=requests.Session(); s.post(f"{EXT}/rest/login",json={"emailOrLdapLoginId":EMAIL,"password":PASSWORD},timeout=30)
wf=s.get(f"{EXT}/rest/workflows/{WF_ID}",timeout=30).json().get("data",{})
vid=wf.get("versionId")
r=s.post(f"{EXT}/rest/workflows/{WF_ID}/activate",json={"versionId":vid},timeout=60)
print("activate:",r.status_code,"| active:",r.json().get("data",{}).get("active"))
time.sleep(5)

print("=== [5] 创建测试 Deployment + 触发扩缩容 1->3 ===")
o,e=run("kubectl create deploy %s -n %s --image=%s --replicas=1 --dry-run=client -o yaml | kubectl apply -f -; sleep 2; kubectl get deploy %s -n %s -o jsonpath='{.spec.replicas}'" % (TEST_DEP,TEST_NS,TEST_IMG,TEST_DEP,TEST_NS))
print("创建后 replicas:",o.strip())
payload={"namespace":TEST_NS,"deployment":TEST_DEP,"replicas":3,"operator":"n8n-ops-wiring-test"}
rr=s.post(f"{EXT}/webhook/ops/scale",json=payload,timeout=120)
print("webhook:",rr.status_code,"| resp:",rr.text[:400])
time.sleep(4)
ok,ready=run("kubectl get deploy %s -n %s -o jsonpath='{.spec.replicas}'" % (TEST_DEP,TEST_NS))
print("扩缩容后 spec.replicas:",ok.strip())

print("=== [6] 复核 & 清理 ===")
# 验证新 pod 是否被调度（arm 节点 busybox 镜像可在 cluster 内重建拉取；用 proxy 可达）
pods,_=run("kubectl get pods -n %s -l app=%s -o jsonpath='{.items[*].metadata.name}'.strip() | awk '{print NF}'" % (TEST_NS, TEST_DEP))
print("ops-nginx pods 数量:",pods.strip())
# 回滚测试 deployment 到 1
run("kubectl scale deploy %s -n %s --replicas=1" % (TEST_DEP,TEST_NS))
print("已回滚至 1（测试对象保留，便于复测）")
c.close()
print("DONE")