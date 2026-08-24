#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全流程 B-2: n8n 自助扩缩容(扩到5) -> ArgoCD selfHeal 收敛回 git 终态(2)"""
import time, requests, paramiko

c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.10.195",username="raiden",password="<SSH_PASS>",timeout=20)
env="export KUBECONFIG=/home/raiden/.kube/config; export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16; "
def run(cmd,t=120):
    _,so,se=c.exec_command(env+cmd,timeout=t); return so.read().decode(),se.read().decode()

EXT="http://192.168.10.195:30088"
print("=== n8n 就绪: GET 首页 ===")
o,_=run("curl -s -o /dev/null -w '%%{http_code}\\n' %s/ 2>&1" % EXT)
print("n8n http:", o.strip())

print("=== 前置: 确认 ArgoCD 当前终态 replicas=2 ===")
o,_=run("kubectl get deploy ops-nginx -n ops -o jsonpath='{.spec.replicas}/ready{.status.readyReplicas}/img{.spec.template.spec.containers[0].image}{\"\\n\"}'")
print(o.strip())

print("\n=== 触发 n8n 自助运维 webhook: 扩到 5 ===")
s=requests.Session()
lg=s.post(f"{EXT}/rest/login",json={"emailOrLdapLoginId":"admin@k3s.local","password":"<N8N_PASSWORD>"},timeout=30)
print("login:", lg.status_code)
payload={"namespace":"ops","deployment":"ops-nginx","replicas":5,"operator":"e2e-fulltest"}
rr=s.post(f"{EXT}/webhook/ops/scale",json=payload,timeout=120)
print("webhook resp:", rr.status_code, rr.text[:400])
time.sleep(8)
o,_=run("kubectl get deploy ops-nginx -n ops -o jsonpath='n8n扩后 replicas={.spec.replicas} ready={.status.readyReplicas}{\"\\n\"}'")
print(o.strip())

print("\n=== 等 ArgoCD selfHeal 收敛回 2 ===")
recovered=False
for i in range(24):
    o,_=run("kubectl get deploy ops-nginx -n ops -o jsonpath='{.spec.replicas}'")
    if o.strip()=="2":
        print(f"[{i*10}s] ArgoCD 已收敛 spec.replicas->2"); recovered=True; break
    time.sleep(10)
if not recovered:
    print("!!! 未在 240s 内收敛回 2")
o,_=run("kubectl get deploy ops-nginx -n ops -o jsonpath='FINAL replicas={.spec.replicas} ready={.status.readyReplicas}/{.spec.replicas} img={.spec.template.spec.containers[0].image}{\"\\n\"}'")
print(o.strip())
o,_=run("kubectl get app -n argocd -o wide 2>&1")
print("apps:", o.strip())

# 读 n8n 该次执行 detail 确认链路完整
print("\n=== n8n 最近一次自助运维执行 ===")
r=s.get(f"{EXT}/rest/executions?limit=20",timeout=30).json()
data=r.get("data",{})
cands=data.get("results",[]) if isinstance(data,dict) else data
target=None
for ex in cands:
    if (ex.get("workflowName") or ((ex.get("workflowData") or {}).get("name") or ""))=="自助运维-扩缩容(ops scale)":
        target=ex; break
if target:
    print("exec id=",target.get("id"),"status=",target.get("status"))
    det=s.get(f"{EXT}/rest/executions/%s"%target.get("id"),timeout=30).json().get("data",{})
    print("finished=", det.get("finished"), "mode=",det.get("mode"))
else:
    print("未找到自助运维工作流执行(可能工作流名不同), 但 webhook 已返回")
c.close()