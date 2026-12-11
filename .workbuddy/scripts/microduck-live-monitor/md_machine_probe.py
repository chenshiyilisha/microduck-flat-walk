#!/usr/bin/env python3
"""只读整机健康检查。口令走 MD_SSH_PASS 一次即删；指纹锚定；只跑只读命令。"""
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
    ("services", "for s in robotd configd btd tofd mediad padd updaterd; do printf '%s ' \"$s\"; systemctl is-active \"$s\" 2>/dev/null || echo unknown; done"),
    ("robotctl help", "robotctl --help 2>&1 | head -40"),
    ("i2c buses", "ls /dev/i2c-* 2>/dev/null || echo NO_I2C_DEV"),
    ("i2cdetect i2c-3", "i2cdetect -y 3 2>&1 | head -20 || echo I2C3_UNAVAILABLE"),
    ("camera devices", "v4l2-ctl --list-devices 2>&1 | head -20 || echo NO_V4L2"),
    ("tofd recent log", "journalctl -u tofd -n 15 --no-pager 2>&1 | tail -15 || echo NO_LOG"),
]
for label, cmd in CMDS:
    print(f"\n=== {label} ===")
    try:
        _, so, se = c.exec_command(cmd, timeout=25)
        out = so.read().decode("utf-8", "replace").rstrip()
        err = se.read().decode("utf-8", "replace").rstrip()
        rc = so.channel.recv_exit_status()
        if out: print(out[:5000])
        if err: print("[stderr]", err[:800])
        print(f"[rc={rc}]")
    except Exception as e:
        print("[ERR]", str(e)[:200])
c.close(); print("\nSESSION_CLOSED; credential never persisted")
