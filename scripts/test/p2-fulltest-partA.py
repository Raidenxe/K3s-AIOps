#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上传并执行全流程测试 Part A"""
import paramiko
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.10.195",username="raiden",password="<SSH_PASS>",timeout=20)
sftp=c.open_sftp(); sftp.put("p2-fulltest-partA.sh","/tmp/p2-fulltest-partA.sh"); sftp.close()
_,so,se=c.exec_command("bash /tmp/p2-fulltest-partA.sh 2>&1",timeout=480)
print(so.read().decode())
print("ERR:",se.read().decode()[:400])
c.close()