#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板上只读探针：抓 19:45:16 总线恢复窗口前后所有服务的 journal 原文。

墙钟在 17:47:47 已由 NTP 校准，故 19:44–19:45 的 journal 时间戳可信（§33）。
目的：看 robotd 从「全部 15 舵机 Sync Read 超时」突然恢复的 ~20s 内，
      有没有供电/硬件/USB/内核层的伴随事件，为根因（供电时序 vs 物理层）提供线索。
只收集不修改；输出单行 JSON。
"""
from __future__ import annotations

import json
import subprocess

# 恢复窗口：最后一次 loud waiting 19:44:56 -> takeoff 19:45:16（墙钟校准后可信）
SINCE = "2026-12-06 19:44:30"
UNTIL = "2026-12-06 19:45:50"


def run(argv, timeout=60):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout, "err": (p.stderr or "")[:800]}
    except Exception as exc:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(exc).__name__, exc)}


def main():
    # 全服务（kernel + 用户态），short-iso，恢复窗口
    jr = run(["journalctl", "-b", "--no-pager", "-o", "short-iso",
              "--since", SINCE, "--until", UNTIL], timeout=90)
    lines = (jr.get("out") or "").splitlines()

    # 内核层关键：USB/串口/电源/regulator/HAT/I2C
    KW = ["ttyS", "serial", "uart", "regulator", "power", "vdd", "3v3", "5v",
          "i2c", "reset", "probe", "deassert", " usb", "hid", "rk808", "pwm"]
    kern = [ln.strip() for ln in lines if any(k in ln.lower() for k in KW)]
    # 用户态非 robotd 事件（排除海量 waiting）
    others = [ln.strip() for ln in lines
              if "robotd" not in ln and "hardware initialization waiting" not in ln]
    robotd_key = [ln.strip() for ln in lines
                  if "robotd" in ln and ("waiting" not in ln or "startup torque OFF confirmed" in ln)]

    out = {
        "since": SINCE, "until": UNTIL,
        "journal_rc": jr.get("rc"), "journal_err": jr.get("err"),
        "total_lines": len(lines),
        "kernel_hardware_lines": kern[:120],
        "other_service_lines": others[:120],
        "robotd_key_lines": robotd_key[:60],
    }
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
