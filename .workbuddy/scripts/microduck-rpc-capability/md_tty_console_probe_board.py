#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板上只读探针：确认 /dev/ttyS2 是否被系统 console/getty 占用。

-motivation（2026-12-06）：Radxa 官方硬件接口文档明确 UART2_M0
 （40-pin Pin8 TX / Pin10 RX = /dev/ttyS2）是 ZERO 3 默认 debug serial /
 U-Boot console，不建议当普通 UART；社区一手踩坑亦记录 kernel console
 或 agetty 占 ttyS2 会导致舵机 Sync Read 全 ID 不应答、rx_bytes=0。
 本探针只读收集证据，不改 u-boot/内核命令行、不停服务、不碰总线写。

输出：一行 JSON 到 stdout；缺失字段一律 None，不猜。
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

BOOT_FILES = (
    "/etc/default/u-boot",
    "/boot/armbianEnv.txt",
    "/boot/uEnv.txt",
    "/boot/extlinux/extlinux.conf",
)


def run(argv):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=10)
        return {"rc": p.returncode, "out": p.stdout.strip(), "err": p.stderr.strip()}
    except Exception as exc:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(exc).__name__, exc)}


def read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None


def boot_console_lines():
    out = {}
    for path in BOOT_FILES:
        text = read_text(path)
        if text is None:
            out[path] = None
            continue
        lines = [line.strip() for line in text.splitlines()
                 if any(k in line.lower() for k in ("console", "ttyS2", "uart2", "overlay"))]
        out[path] = lines[:40]
    return out


def main():
    cmdline = read_text("/proc/cmdline")
    console_tokens = None
    if cmdline is not None:
        console_tokens = [tok for tok in cmdline.split() if tok.startswith("console=")]
    serial = run(["systemctl", "is-active", "serial-getty@ttyS2.service"])
    enabled = run(["systemctl", "is-enabled", "serial-getty@ttyS2.service"])
    ps = run(["ps", "-eo", "pid,comm,args"])
    getty_lines = [line for line in ps["out"].splitlines()
                   if "getty" in line and ("ttyS2" in line or "uart2" in line)]
    fuser = run(["fuser", "-v", "/dev/ttyS2"])
    dmesg = run(["dmesg"])
    dmesg_lines = [line for line in dmesg["out"].splitlines()
                   if any(k in line.lower() for k in ("ttys2", "uart2", "console"))][:40]

    result = {
        "provenance": "BOARD_TTY_CONSOLE_READONLY_PROBE",
        "captured_at_epoch": time.time(),
        "note": "read-only; no u-boot/cmdline/config change; no service stop; no bus write",
        "kernel_cmdline": cmdline.strip() if cmdline else None,
        "console_tokens": console_tokens,
        "serial_getty_active": serial["out"] or None,
        "serial_getty_enabled": enabled["out"] or None,
        "getty_processes": getty_lines or None,
        "fuser_ttyS2": fuser,
        "dmesg_tty_console_lines": dmesg_lines or None,
        "boot_files": boot_console_lines(),
    }
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
