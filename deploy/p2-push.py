#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2-C: 写入 gitee 凭据并推送 main 分支"""
import paramiko
TOKEN="<GITEE_PAT>"
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.10.195",username="raiden",password="<SSH_PASS>",timeout=20)
env="export GIT_TERMINAL_PROMPT=0; "
# 写入 git-credentials + 开启 store helper
cfg="""echo 'https://raidenex:%s@gitee.com' > /home/raiden/.git-credentials
chmod 600 /home/raiden/.git-credentials
git config --global credential.helper store
cd /tmp/k3stest
timeout 60 git push -u origin main 2>&1 | tail -15
echo '=== ls-remote after push ==='
git ls-remote --heads origin
""" % TOKEN
_,so,se=c.exec_command(env+cfg,timeout=90)
print(so.read().decode()); print("ERR:",se.read().decode()[:300]); c.close()