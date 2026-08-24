#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""远程 SSH 执行助手：在 K3s 服务器上执行命令。
用法:
  python ssh-run.py <host> <cmd> [--sudo] [--kube ssh或n8n]
默认用户 raiden / 密码 0000。
-kube 参数会把 KUBECONFIG 与代理环境变量一并注入。
"""
import sys
import paramiko

HOST = str(sys.argv[1])
CMD = sys.argv[2]
SUDO = "--sudo" in sys.argv
KUBE = "--kube" in sys.argv
USER = "raiden"
PASSW = "<SSH_PASS>"

base_env = "export KUBECONFIG=/home/raiden/.kube/config; "
if KUBE:
    base_env += "export http_proxy=http://192.168.10.190:7890 https_proxy=http://192.168.10.190:7890 "
    base_env += "export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,.cluster.local,.svc,metadata; "

if SUDO:
    full = base_env + "sudo bash -c " + repr(CMD.replace("'", "'\\''"))
else:
    full = base_env + CMD

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(HOST, username=USER, password=PASSW, timeout=20)
stdin, stdout, stderr = client.exec_command(full, timeout=600, get_pty=True)
stdin.write(PASSW + "\n")
stdin.flush()
out = stdout.read().decode("utf-8", "replace")
err = stderr.read().decode("utf-8", "replace")
code = stdout.channel.recv_exit_status()
print(out)
if err.strip():
    print("--- STDERR ---")
    print(err)
client.close()
sys.exit(code if code is not None else 0)