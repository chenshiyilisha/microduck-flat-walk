#!/usr/bin/env python3
"""一次性只读诊断：MicroDuck 板 (Radxa ZERO 3W) USB-C1 OTG / gadget / NCM 现状。

- 口令仅运行时从 .workbuddy/credentials.local.md 读入内存，不进 argv / 文件 / 日志 / 文档。
- 只执行只读命令（cat/ls/ip link/systemctl status/dmesg 读），不改任何板配置。
- 目标 IP 由参数给出（当前真 IP 192.168.1.254）。
"""
import os
import re
import sys

HOST = sys.argv[1] if len(sys.argv) > 1 else "192.168.1.254"
HERE = os.path.dirname(os.path.abspath(__file__))
CRED = os.path.abspath(os.path.join(HERE, "..", "..", "credentials.local.md"))


def load_pass():
    txt = open(CRED, encoding="utf-8").read()
    m = re.search(r"口令[：:]\s*`([^`]+)`", txt)
    if not m:
        raise SystemExit("NO_PASSWORD_IN_CRED_FILE")
    return m.group(1)


# (label, shell command) —— 全部只读
CMDS = [
    ("MODEL", "cat /proc/device-tree/model 2>/dev/null; echo"),
    ("KERNEL", "uname -a"),
    ("UDC_LIST", "ls -l /sys/class/udc/ 2>/dev/null; for u in /sys/class/udc/*; do echo -n \"state=\"; cat \"$u/state\" 2>/dev/null; done"),
    ("USB_DEVICES", "lsusb 2>/dev/null | head -20"),
    ("IP_LINK", "ip -brief link 2>/dev/null"),
    ("GADGET_CFGFS", "ls -la /sys/kernel/config/usb_gadget/ 2>/dev/null; for g in /sys/kernel/config/usb_gadget/*; do echo -n \"$g UDC=\"; cat \"$g/UDC\" 2>/dev/null; echo; done"),
    ("OVERLAY_FILES", "ls -1 /boot/dtb-*/rockchip/overlay/ 2>/dev/null | grep -iE 'dwc3|peripheral|usb|ncm' | head -40"),
    ("HW_ENV", "cat /boot/hw_env 2>/dev/null | grep -iE 'overlay|dwc3|peripheral|ncm' | head -40; echo '--- extlinux ---'; cat /boot/extlinux/extlinux.conf 2>/dev/null | grep -iE 'overlay|append|label|INITRD|LINUX' | head -40"),
    ("RSETUP", "command -v rsetup 2>/dev/null; rsetup --version 2>/dev/null | head -3"),
    ("NCM_UNITS", "systemctl list-unit-files 2>/dev/null | grep -iE 'ncm|gadget|usb' | head -30; echo '--- enabled ---'; ls -1 /etc/systemd/system/multi-user.target.wants/ 2>/dev/null | grep -iE 'ncm|gadget|usb'"),
    ("NCM_STATUS", "systemctl status 'radxa-ncm@*' --no-pager 2>/dev/null | head -25"),
    ("DMESG_USB", "dmesg 2>/dev/null | grep -iE 'dwc3|device mode|host mode|type-c|typec|usb0|gadget|ncm' | tail -40"),
    ("BOOT_BACKUPS", "ls -la /boot/ 2>/dev/null | grep -iE 'backup|bak|extlinux|hw_env|dtb' | head -30"),
]

pw = load_pass()
try:
    import paramiko
except ImportError:
    raise SystemExit("NO_PARAMIKO")

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
try:
    client.connect(HOST, username="radxa", password=pw, timeout=8,
                   allow_agent=False, look_for_keys=False)
except Exception as e:
    print("SSH_CONNECT_FAIL", type(e).__name__, str(e)[:200])
    raise SystemExit(2)
finally:
    pw = None

print("SSH_OK", HOST)
for label, cmd in CMDS:
    try:
        stdin, stdout, stderr = client.exec_command(cmd, timeout=10)
        out = stdout.read().decode("utf-8", "replace").rstrip()
        err = stderr.read().decode("utf-8", "replace").rstrip()
        print("\n===== %s =====" % label)
        if out:
            print(out)
        if err:
            print("[stderr]", err[:400])
    except Exception as e:
        print("\n===== %s =====\n[exec fail] %s" % (label, str(e)[:200]))
client.close()
del pw
