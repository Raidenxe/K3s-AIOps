#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2-B: 在 /tmp/k3stest 构建仓库内容并提交；末尾尝试匿名 push（曝光认证需求）"""
import paramiko
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.10.195",username="raiden",password="<SSH_PASS>",timeout=20)
env="export GIT_TERMINAL_PROMPT=0; "
sftp=c.open_sftp()
base="/tmp/k3stest"
files={
 base+"/apps/ops/ops-nginx/deployment.yaml":
"""apiVersion: apps/v1
kind: Deployment
metadata:
  name: ops-nginx
  namespace: ops
  labels:
    app: ops-nginx
spec:
  replicas: 2
  selector:
    matchLabels:
      app: ops-nginx
  template:
    metadata:
      labels:
        app: ops-nginx
    spec:
      containers:
        - name: ops-nginx
          image: nginx:1.27
          ports:
            - containerPort: 80
""",
 base+"/apps/ops/ops-nginx/service.yaml":
"""apiVersion: v1
kind: Service
metadata:
  name: ops-nginx
  namespace: ops
  labels:
    app: ops-nginx
spec:
  type: ClusterIP
  selector:
    app: ops-nginx
  ports:
    - port: 80
      targetPort: 80
""",
 base+"/apps/ops/ops-nginx/kustomization.yaml":
"""resources:
  - deployment.yaml
  - service.yaml
""",
 base+"/argocd/apps/ops-nginx/application.yaml":
"""apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: ops-nginx
  namespace: argocd
spec:
  project: ops
  source:
    repoURL: https://gitee.com/raidenex/k3stest.git
    path: apps/ops/ops-nginx
    targetRevision: main
  destination:
    server: https://kubernetes.default.svc
    namespace: ops
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
    syncOptions:
      - CreateNamespace=true
""",
 base+"/argocd/root/application.yaml":
"""apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: k3s-gitops-root
  namespace: argocd
spec:
  project: default
  source:
    repoURL: https://gitee.com/raidenex/k3stest.git
    path: argocd/apps
    targetRevision: main
  destination:
    server: https://kubernetes.default.svc
    namespace: argocd
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
    syncOptions:
      - CreateNamespace=true
""",
 base+"/argocd/project-ops.yaml":
"""apiVersion: argoproj.io/v1alpha1
kind: AppProject
metadata:
  name: ops
  namespace: argocd
spec:
  sourceRepos:
    - https://gitee.com/raidenex/k3stest.git
  destinations:
    - server: https://kubernetes.default.svc
      namespace: ops
  clusterResourceWhitelist:
    - group: ""
      kind: Namespace
  sourceNamespaces:
    - ops
""",
}
for path,content in files.items():
    p=path.rsplit("/",1)
    import os
    mk="mkdir -p "+os.path.dirname(path)
    _,so,se=c.exec_command(mk); so.read()
    with sftp.open(path,"w") as f: f.write(content)
sftp.close()
print("files written")

cmds=[
 "cd /tmp/k3stest && git checkout -b main 2>&1 | tail -2",
 "cd /tmp/k3stest && git add -A && git commit -m 'K3s GitOps: ops-nginx App-of-Apps' 2>&1 | tail -3",
 "cd /tmp/k3stest && git branch --set-upstream-to=origin/main main 2>/dev/null; timeout 40 git push -u origin main 2>&1 | tail -15",
]
for cmd in cmds:
    _,so,se=c.exec_command(env+cmd,timeout=80)
    print("$",cmd.split('&&')[-1].strip()[:60]); print(so.read().decode()); print("ERR:",se.read().decode()[:300])
c.close()