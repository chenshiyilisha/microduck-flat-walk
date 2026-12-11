#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：PS5 DualSense 遥控接入栈侦察。

抓五类证据，全部只读（不发意图、不改配对、不写寄存器）：
  1. 内核版本 + CONFIG_HID_PLAYSTATION + 已加载 hid_playstation 模块
  2. BlueZ 版本 + 蓝牙适配器 + UserspaceHID / Privacy 配置
  3. 已配对/已信任设备列表（bluetoothctl paired-devices / devices）
  4. /dev/input 设备名（是否已有 DualSense / Sony 设备节点）
  5. padd.service 状态 + journal 里 pad 名称线索

print 一行 JSON 到 stdout。口令由 runner 从 stdin 喂 sudo，脚本自身不碰凭据。
"""
import json
import subprocess
import sys


def run(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"rc": r.returncode, "out": r.stdout[-6000:], "err": r.stderr[:400]}
    except Exception as e:
        return {"error": repr(e)}


def parse_kernel_config(text):
    """纯函数：CONFIG_HID_PLAYSTATION 三态。"""
    if "CONFIG_HID_PLAYSTATION=m" in text:
        return "module"
    if "CONFIG_HID_PLAYSTATION=y" in text:
        return "builtin"
    if "# CONFIG_HID_PLAYSTATION is not set" in text:
        return "disabled"
    return "absent"


def parse_paired(text):
    """纯函数：从 bluetoothctl paired-devices 抽 MAC 列表。"""
    import re
    return re.findall(r"(?i)^(?:Device\s+)?([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})", text, re.M)


def has_dualsense(text):
    """纯函数：设备名里是否出现 DualSense / Sony 控制器线索。

    注意：不能用裸 'wireless controller'——Xbox 也叫这个名字，会误判（负对照抓出过）。
    """
    low = text.lower()
    return any(k in low for k in ("dualsense", "dualshock", "sony interactive"))


def selftest():
    c = []
    # 真判据
    c.append(("module", parse_kernel_config("CONFIG_HID_PLAYSTATION=m\n") == "module"))
    c.append(("builtin", parse_kernel_config("CONFIG_HID_PLAYSTATION=y\n") == "builtin"))
    c.append(("disabled", parse_kernel_config("# CONFIG_HID_PLAYSTATION is not set\n") == "disabled"))
    c.append(("absent", parse_kernel_config("nothing here\n") == "absent"))
    c.append(("paired", parse_paired("Device 78:86:2E:BB:13:28 Xbox\nDevice AA:BB:CC:DD:EE:FF PS5\n") ==
              ["78:86:2E:BB:13:28", "AA:BB:CC:DD:EE:FF"]))
    c.append(("no-paired", parse_paired("no devices available\n") == []))
    c.append(("ds-yes", has_dualsense("Sony Interactive Entertainment DualSense Wireless Controller")))
    c.append(("ds-no", not has_dualsense("Xbox Wireless Controller")))
    # 负对照：改坏必红
    c.append(("neg-config", parse_kernel_config("CONFIG_HID_PLAYSTATION=m\n") != "disabled"))
    c.append(("neg-mac", parse_paired("Device ZZ:ZZ:ZZ:ZZ:ZZ:ZZ bogus\n") == []))
    ok = all(v for _, v in c)
    print(json.dumps({"selftest": ok, "checks": len(c), "negative_controls": 2,
                      "detail": {k: v for k, v in c}}, ensure_ascii=False))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()

    out = {}
    # 1 内核
    out["uname"] = run(["uname", "-r"])
    out["hid_ps_config"] = {
        "boot_config": run(["sh", "-c", "grep -h CONFIG_HID_PLAYSTATION /boot/config-$(uname -r) 2>/dev/null || echo ABSENT"]),
        "proc_config": run(["sh", "-c", "grep -h HID_PLAYSTATION /proc/config.gz 2>/dev/null || true"]),
        "lsmod": run(["sh", "-c", "lsmod | grep -i playstation || echo NOT_LOADED"]),
    }
    kcfg = out["hid_ps_config"]["boot_config"].get("out", "")
    out["hid_ps_verdict"] = parse_kernel_config(kcfg)

    # 2 BlueZ + 蓝牙栈
    out["bluez"] = run(["bluetoothctl", "--version"])
    out["bt_adapter"] = run(["bluetoothctl", "show"])
    out["bt_config"] = {
        "input_conf": run(["sh", "-c", "grep -iE 'UserspaceHID' /etc/bluetooth/input.conf 2>/dev/null || echo ABSENT"]),
        "main_privacy": run(["sh", "-c", "grep -iE 'Privacy' /etc/bluetooth/main.conf 2>/dev/null || echo ABSENT"]),
    }

    # 3 已配对设备（只读查询）
    # BlueZ 5.82 已删除 `paired-devices`，用 `list`（只列已配对设备）；
    # `devices` 作为补充（列最近设备，未必已配对）。
    paired = run(["bluetoothctl", "list"])
    devices = run(["bluetoothctl", "devices"])
    out["paired_devices"] = paired
    out["all_devices"] = devices
    out["paired_macs"] = parse_paired(paired.get("out", ""))
    out["pairable"] = "Pairable: yes" in out["bt_adapter"].get("out", "")

    # 4 输入设备节点
    out["input_devices"] = run(["sh", "-c",
        "for f in /dev/input/event*; do [ -e \"$f\" ] || continue; "
        "n=$(cat /sys/class/input/$(basename $f)/device/name 2>/dev/null); "
        "echo \"$f $n\"; done"])
    out["dualsense_node_present"] = has_dualsense(out["input_devices"].get("out", ""))

    # 5 padd 状态 + journal 线索
    out["padd_show"] = run(["systemctl", "show", "padd.service", "-p", "ActiveState",
                            "-p", "SubState", "-p", "ExecStart", "--no-pager"])
    j = run(["journalctl", "-u", "padd", "-b", "--no-pager", "-n", "120"])
    out["padd_journal"] = j
    out["padd_journal_has_pad"] = has_dualsense(j.get("out", ""))

    # 6 robotctl pad.status（只读，走 CLI；失败也记录）
    out["pad_status"] = run(["robotctl", "pad", "status"])

    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
