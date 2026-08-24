#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import paramiko, time
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.10.195",username="raiden",password="<SSH_PASS>",timeout=20)
env=("export KUBECONFIG=/home/raiden/.kube/config; "
     "export GIT_TERMINAL_PROMPT=0; "
     "export http_proxy=http://192.168.10.190:7890; export https_proxy=http://192.168.10.190:7890; "
     "export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16; ")
def run(cmd,t=120):
    _,so,se=c.exec_command(env+cmd,timeout=t); return so.read().decode(),se.read().decode()

# 1) 更新 git 根 manifest 加 recurse，commit+push
o,_=run("cd /tmp/k3stest && "
        "python3 - <<'PY'\nimport re\nf='argocd/root/application.yaml'\ns=open(f).read()\ns=s.replace('  source:', '  source:\\n    directory:\\n      recurse: true', 1)\nopen(f,'w').write(s)\nprint('patched')\nPY\n"
        "git add argocd/root/application.yaml && git commit -m 'chore(root): enable directory recursive render for app-of-apps' 2>&1 | tail -1 && "
        "timeout 60 git push origin main 2>&1 | tail -3")
print("git:", o.strip())

# 2) 校正实时根 app source.directory.recurse
o,_=run("kubectl patch app k3s-gitops-root -n argocd --type merge -p '{\"spec\":{\"source\":{\"directory\":{\"recurse\":true}}}}' 2>&1")
print("patch app:", o.strip())

# 3) 触发 sync
o,_=run("kubectl patch app k3s-gitops-root -n argocd --type merge -p '{\"operation\":{\"sync\":{\"revision\":\"HEAD\",\"prune\":true}}}' 2>&1")
print("sync:", o.strip())

for i in range(18):
    o,_=run("kubectl get app -n argocd --no-headers 2>&1")
    if 'ops-nginx' in o:
        print(f"[{i*10}s] child app appeared"); break
    time.sleep(10)
print("=== apps ===")
o,_=run("kubectl get app -n argocd -o wide 2>&1")
print(o)
print("=== ops-nginx deployment ===")
o,_=run("kubectl get deploy ops-nginx -n ops -o wide 2>&1")
print(o)
c.close()