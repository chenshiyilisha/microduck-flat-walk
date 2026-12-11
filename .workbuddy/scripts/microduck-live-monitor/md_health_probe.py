#!/usr/bin/env python3
"""只读机器人整机 health + 摄像头识别 + ToF 地址探测。口令一次即删；指纹锚定。"""
import os, sys, base64, hashlib
import paramiko

HOST = os.environ.pop("MD_HOST", None) or "192.168.50.216"  # MD_HOST 可覆盖（板子 IP 曾变 192.168.0.11）；默认不变
USER = "radxa"
PW = os.environ.pop("MD_SSH_PASS", None)
if not PW:
    print("NO_CREDENTIAL"); sys.exit(2)
EXPECTED_FP = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"

def fp(k):
    return "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(k.get_base64())).digest()).decode().rstrip("=")

class P(paramiko.MissingHostKeyPolicy):
    def missing_host_key(self, client, hostname, key):
        a = fp(key); print("HOSTKEY " + ("MATCH" if a == EXPECTED_FP else "MISMATCH"))
        if a != EXPECTED_FP: raise paramiko.SSHException("HOSTKEY_MISMATCH")

c = paramiko.SSHClient(); c.set_missing_host_key_policy(P())
c.connect(HOST, username=USER, password=PW, look_for_keys=False, allow_agent=False, timeout=12, banner_timeout=12, auth_timeout=12)
PW = None

CMDS = [
    ("robotctl health", "robotctl health 2>&1 | head -200"),
    ("robotctl version", "robotctl version 2>&1 | head -60"),
    ("camera media entities", "media-ctl -p -d /dev/media0 2>&1 | grep -iE 'entity|IMX219|ov|sensor|format' | head -40 || echo NO_MEDIACTL"),
    ("tofd 0x29 hint", "journalctl -u tofd --no-pager 2>&1 | grep -iE '0x29|0x52|nothing answered|sensor found|stream' | tail -20 || echo NO_HINT"),
]
for label, cmd in CMDS:
    print(f"\n=== {label} ===")
    try:
        _, so, se = c.exec_command(cmd, timeout=30)
        out = so.read().decode("utf-8", "replace").rstrip()
        err = se.read().decode("utf-8", "replace").rstrip()
        rc = so.channel.recv_exit_status()
        if out: print(out[:9000])
        if err: print("[stderr]", err[:800])
        print(f"[rc={rc}]  (NOTE: health rc=5 = degraded JSON, not CLI failure)")
    except Exception as e:
        print("[ERR]", str(e)[:200])
c.close(); print("\nSESSION_CLOSED; credential never persisted")
