#!/usr/bin/env python3
"""只读 SSH 命令执行器：口令从 .workbuddy/credentials.local.md 运行时读入内存。

用法: python md_ssh_exec.py <HOST> "<shell command>"
- 口令不进 argv / 文件 / 日志 / 文档。
- 本脚本本身不判断命令是否有副作用，调用方须自行保证只读。
"""
import os
import re
import sys

HOST = sys.argv[1]
CMD = sys.argv[2]
HERE = os.path.dirname(os.path.abspath(__file__))
CRED = os.path.abspath(os.path.join(HERE, "..", "..", "credentials.local.md"))

txt = open(CRED, encoding="utf-8").read()
m = re.search(r"口令[：:]\s*`([^`]+)`", txt)
if not m:
    raise SystemExit("NO_PASSWORD_IN_CRED_FILE")
pw = m.group(1)

import paramiko
client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
try:
    client.connect(HOST, username="radxa", password=pw, timeout=8,
                   allow_agent=False, look_for_keys=False)
finally:
    pw = None
try:
    stdin, stdout, stderr = client.exec_command(CMD, timeout=25)
    out = stdout.read().decode("utf-8", "replace").rstrip()
    err = stderr.read().decode("utf-8", "replace").rstrip()
    print(out)
    if err:
        print("[stderr]", err[:1000])
finally:
    client.close()
