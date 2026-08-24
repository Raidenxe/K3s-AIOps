#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import paramiko, time
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.10.195",username="raiden",password="<SSH_PASS>",timeout=20)
env="export KUBECONFIG=/home/raiden/.kube/config; export no_proxy=localhost,127.0.0.1; "
def run(cmd,t=90):
    _,so,se=c.exec_command(env+cmd,timeout=t); return so.read().decode(),se.read().decode()
c2=paramiko.SSHClient(); c2.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c2.connect("192.168.10.195",username="raiden",password="<SSH_PASS>",timeout=20)
c2.exec_command("export KUBECONFIG=/home/raiden/.kube/config; kubectl port-forward -n monitoring svc/loki 3100:3100 >/tmp/pf.log 2>&1 &")
time.sleep(5)
# 固定 ns 时间戳（Unix秒，ISO可解析UTC）
now_ns=int(time.time()*1e9)
start=now_ns-3600*1e9  # 1h 前
end=now_ns+5*60*1e9
print("=== count_over_time 1h (kube-audit) ===")
o,_=run("curl -sG http://127.0.0.1:3100/loki/api/v1/query_range "
        "--data-urlencode 'query=count_over_time({job=\"kube-audit\"}[1h])' "
        "--data-urlencode 'start=%d' --data-urlencode 'end=%d' 2>&1" % (int(start), int(end)))
print(o.strip()[:600])
print()
print("=== 抽取最近1条审计并查看 verb/objectRef ===")
o,_=run("curl -sG http://127.0.0.1:3100/loki/api/v1/query_range "
        "--data-urlencode 'query={job=\"kube-audit\",service_name=\"kube-audit\"}' "
        "--data-urlencode 'start=%d' --data-urlencode 'end=%d' --data-urlencode 'limit=1' 2>&1" % (int(start), int(end)))
txt=o.strip()
print(txt[:1200])
c2.exec_command("pkill -f 'port-forward.*loki'")
c.close()