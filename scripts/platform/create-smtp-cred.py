#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通过 n8n 内部 API 创建 smtp 凭据，返回其 id 供工作流引用。
先试标准字段；若失败打印返回的可用类型/校验提示。"""
import requests, json
N8N_EXT="http://192.168.10.195:30088"
EMAIL="admin@k3s.local"; PASSWORD="<N8N_PASSWORD>"
SECRET="<SMTP_PASSWORD>"
s=requests.Session()
r=s.post(f"{N8N_EXT}/rest/login", json={"emailOrLdapLoginId":EMAIL,"password":PASSWORD}, timeout=30)
print("login:",r.status_code)

# 先看凭据类型接口的原始返回（可能是405/需要header）
try:
    r=s.get(f"{N8N_EXT}/rest/credential-types", timeout=30)
    print("credential-types status:", r.status_code, "| len:", len(r.text), "| head:", r.text[:120])
except Exception as e:
    print("ct err:", e)

payload={
  "name": "163-SMTP-告警",
  "type": "smtp",
  "data": {
     "host": "smtp.163.com",
     "port": 465,
     "ssl": True,
     "user": "<SMTP_EMAIL>",
     "password": SECRET,
     "senderName": "K3s告警分析"
  }
}
try:
    r=s.post(f"{N8N_EXT}/rest/credentials", json=payload, timeout=30)
    print("\ncreate status:", r.status_code)
    txt=r.text
    print("create body:", txt[:600])
    try:
        j=r.json()
        cid=j.get("id") or (j.get("data",{}).get("id") if isinstance(j.get("data"),dict) else None)
        print("\nCREDENTIAL_ID =", cid)
    except Exception:
        pass
except Exception as e:
    print("create error:", e)