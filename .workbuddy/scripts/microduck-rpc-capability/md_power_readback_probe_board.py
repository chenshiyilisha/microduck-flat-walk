#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板上只读探针：SBC 侧是否有软件可读的供电/电压/电流节点。

动机（2026-12-06）：总线静默根因锁「HAT 舵机供电域」，现场需断电量电压。
若 SBC 侧已有可读的电源节点（power_supply/hwmon/iio/PMIC ADC），能先做只读
分层，区分「SBC 供电异常」与「仅 HAT 舵机域异常」，缩小现场范围。

**域边界铁律**：ZERO 3W 由 USB-C 1 供 5V（Radxa 官方 hardware-interface）；
HAT 舵机由独立 +BATT（历史 7.9–8.1V）经 J3/J11 出。SBC 侧读数**不能**替代
舵机域电压测量，只能判 SBC 自身供电是否异常。缺字段一律 None，不猜。

全程只读：只读 sysfs 文件、只列举目录、不写任何节点、不碰总线/intent。
输出单行 JSON。
"""
from __future__ import annotations

import glob
import json
import time
from pathlib import Path

VOLT_HINTS = ("voltage", "volt", "vbat", "vsys", "vin", "current", "power", "adc")


def read(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except Exception:
        return None


def scan_tree(patterns, limit=40):
    out = {}
    for pat in patterns:
        for p in glob.glob(pat)[:limit]:
            val = read(p)
            if val is not None:
                out[p] = val[:120]
    return out


def main():
    ps = scan_tree(["/sys/class/power_supply/*/uevent",
                    "/sys/class/power_supply/*/voltage_now",
                    "/sys/class/power_supply/*/voltage_min_design",
                    "/sys/class/power_supply/*/current_now"])
    hwmon = scan_tree(["/sys/class/hwmon/hwmon*/name",
                       "/sys/class/hwmon/hwmon*/in*_input",
                       "/sys/class/hwmon/hwmon*/in*_label",
                       "/sys/class/hwmon/hwmon*/curr*_input",
                       "/sys/class/hwmon/hwmon*/power*_input"])
    iio = scan_tree(["/sys/bus/iio/devices/iio:device*/name",
                     "/sys/bus/iio/devices/iio:device*/in_voltage*",
                     "/sys/bus/iio/devices/iio:device*/in_current*"])
    regulator = scan_tree(["/sys/kernel/debug/regulator/*/voltage",
                           "/sys/kernel/debug/regulator/*/name"], limit=60)

    # PMIC / ADC 设备树节点（只列名字，不读敏感寄存器）
    dt = {}
    for base in ("/proc/device-tree", "/sys/firmware/devicetree/base"):
        hits = glob.glob(base + "/**/*rk80*", recursive=True)[:20]
        if hits:
            dt[base] = [p.replace(base + "/", "") for p in hits]
            break

    def has_volt(d):
        return any(any(h in k.lower() or h in v.lower() for h in VOLT_HINTS)
                   for k, v in d.items())

    result = {
        "provenance": "BOARD_POWER_READBACK_READONLY_PROBE",
        "captured_at_epoch": time.time(),
        "note": "read-only sysfs enumeration; SBC 5V domain only, NOT the HAT servo +BATT domain",
        "power_supply": ps,
        "hwmon": hwmon,
        "iio": iio,
        "regulator_debugfs": regulator,
        "pmic_dt_nodes": dt or None,
        "has_any_voltage_readback": any(has_volt(d) for d in (ps, hwmon, iio, regulator)),
        "cmdline": read("/proc/cmdline"),
    }
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
