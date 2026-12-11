#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板上只读探针：整机总线静默的下一层根因线索。

只收集，不修改：
  1) robotd 单元自身 journal（waiting_for_bus 前后的原文错误）
  2) robotd NRestarts / ActiveState / Result（重启风暴量化）
  3) I2C3 探测表（复核 2026-12-03 ToF 拉死是否复现；只认 0x18/0x6A/0x29）
  4) /dev/ttyS2 设备属性与持有进程（只读查询，不改波特率）
  5) 内核串口/舵机相关 dmesg 原文

任何字段取不到一律 None，不猜、不伪造；输出单行 JSON。
"""
from __future__ import annotations

import json
import re
import subprocess
import time

KEY_WORDS = (
    "waiting_for_bus", "bus", "serial", "tty", "open", "timeout", "timed out",
    "sync", "port", "error", "fail", "retry", "retrying", "denied", "panic",
    "refus", "startup", "imu", "checksum", "rx", "read",
)
ERR_WORDS = ("error", "fail", "timeout", "timed out", "denied", "panic", "refus", "retry")
EXPECTED_I2C = ("18", "6a", "29")


def run(argv, timeout=25):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout[-20000:], "err": p.stderr[:800]}
    except Exception as exc:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(exc).__name__, exc)}


def interesting_lines(text, words, limit=60):
    out = []
    for ln in (text or "").splitlines():
        low = ln.lower()
        if any(w in low for w in words):
            s = ln.strip()[:240]
            if s and s not in out:
                out.append(s)
    return out[-limit:] or None


def parse_i2c_detect(text):
    """返回 (acks, unexpected)；acks 为十六进制 7-bit 地址小写列表。

    i2cdetect 表含列头 ``0 1 ... f`` 与行号 ``00:``/``10:``；绝不能把整个
    文本丢给正则，否则表头/行号会被误当 ACK（2026-12-06 自抓 bug）。
    只解析形如 ``70: -- 29 -- ...`` 的数据行，列索引即低 4 位。
    ``UU`` 表示内核驱动占用，也算设备在位（与历史文档一致）。
    """
    if not text:
        return None, None
    acks = []
    seen_header = False
    for line in text.splitlines():
        m = re.match(r"^\s*([0-7]0):\s+(.*)$", line)
        if not m:
            # 列头行（含 0..f）跳过；记录见到过，保证空表也有边界
            if "0" in line and "f" in line:
                seen_header = True
            continue
        base = int(m.group(1), 16)
        cols = m.group(2).split()
        if len(cols) != 16:
            continue
        for idx, tok in enumerate(cols):
            low = tok.strip().lower()
            if low not in ("--", ""):
                addr = "%02x" % (base + idx)
                if addr not in acks:
                    acks.append(addr)
    if not seen_header and not acks:
        # 未识别到任何合法数据行：字段不可信，留 None 而不是 []
        return None, None
    unexpected = [a for a in acks if a not in EXPECTED_I2C]
    return sorted(acks), unexpected


def main():
    jr = run(["journalctl", "-u", "robotd.service", "-b", "--no-pager", "-n", "500"], timeout=45)
    show = run(["systemctl", "show", "robotd.service", "-p", "ActiveState", "-p", "SubState",
                "-p", "Result", "-p", "ExecMainStatus", "-p", "NRestarts", "--no-pager"])
    props = {}
    for ln in (show.get("out") or "").splitlines():
        if "=" in ln:
            k, v = ln.split("=", 1)
            props[k.strip()] = v.strip()
    i2c = run(["i2cdetect", "-y", "-r", "3"], timeout=20)
    acks, unexpected = parse_i2c_detect(i2c.get("out"))
    stty = run(["stty", "-F", "/dev/ttyS2", "-a"], timeout=10)  # 仅查询，不带设置参数
    fuser = run(["fuser", "-v", "/dev/ttyS2"], timeout=10)
    stat = run(["stat", "-c", "%A %U:%G %F", "/dev/ttyS2"], timeout=10)
    dmesg = run(["dmesg"], timeout=25)
    dm_lines = interesting_lines(dmesg.get("out"), ("ttys2", "uart2", "serial", "dw-apb-uart"), limit=40)

    result = {
        "provenance": "BOARD_BUS_ROOTCAUSE_READONLY_PROBE",
        "captured_at_epoch": time.time(),
        "note": "read-only; no service change, no i2c write, no tty config change, no bus write, no intent",
        "robotd_journal_relevant": interesting_lines(jr.get("out"), KEY_WORDS, limit=60),
        "robotd_journal_errors": interesting_lines(jr.get("out"), ERR_WORDS, limit=40),
        "robotd_journal_rc": jr.get("rc"),
        "robotd_props": props or None,
        "robotd_props_rc": show.get("rc"),
        "i2c3_detect_raw": i2c.get("out") or None,
        "i2c3_acks": acks,
        "i2c3_unexpected_acks": unexpected,
        "i2c3_acks_complete": (acks is not None and set(EXPECTED_I2C).issubset(set(acks))),
        "i2c3_rc": i2c.get("rc"),
        "ttyS2_stty": stty.get("out") or None,
        "ttyS2_stty_rc": stty.get("rc"),
        "ttyS2_fuser": fuser,
        "ttyS2_stat": stat.get("out") or None,
        "dmesg_serial_lines": dm_lines,
    }
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
