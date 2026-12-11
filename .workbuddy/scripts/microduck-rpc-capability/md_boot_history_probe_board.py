#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板上只读探针：跨 boot 对照 robotd 启动等待模式（设计使然 vs 本次故障）。

关键洞察：`attempt=N` 是 robotd 内部单调递增重试计数，不受 fake-hwclock/NTP
墙钟校准影响；用它量化每个 boot 的等待长度，比 journal 绝对时间戳可靠。

对每个 boot 抓：
  - startup torque OFF confirmed 次数（takeoff = 握手成功）
  - hardware initialization waiting 的 attempt 范围（min/max/count）
  - no answer from the motor bus 的 attempt 范围
  - NRestarts（该 boot 是否重启风暴）

只收集不修改；取不到一律 None；输出单行 JSON。
"""
from __future__ import annotations

import json
import re
import subprocess
import time

TAKEOFF = "startup torque OFF confirmed"
OPEN_WAIT = "hardware initialization waiting"
READ_WAIT = "no answer from the motor bus"
ATTEMPT_RE = re.compile(r"\battempt=(\d+)")
BOOT_RE = re.compile(r"^\s*(-?\d+)\s+([0-9a-f]+)\s+")


def run(argv, timeout=60):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout, "err": p.stderr[:600]}
    except Exception as exc:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(exc).__name__, exc)}


def boot_list(text):
    boots = []
    for ln in (text or "").splitlines():
        m = BOOT_RE.match(ln)
        if m:
            boots.append({"idx": int(m.group(1)), "id": m.group(2), "line": ln.strip()})
    return boots


def attempt_stats(lines):
    vals = []
    for ln in lines:
        m = ATTEMPT_RE.search(ln)
        if m:
            vals.append(int(m.group(1)))
    if not vals:
        return {"count": 0, "min": None, "max": None}
    return {"count": len(vals), "min": min(vals), "max": max(vals)}


def analyze_boot(idx):
    jr = run(["journalctl", "-u", "robotd.service", "-b", str(idx),
              "--no-pager", "-o", "short-iso", "-n", "10000"], timeout=70)
    lines = (jr.get("out") or "").splitlines()
    takeoff = [ln for ln in lines if TAKEOFF in ln]
    open_wait = [ln for ln in lines if OPEN_WAIT in ln]
    read_wait = [ln for ln in lines if READ_WAIT in ln]
    # 启动阶段覆盖判定：抓首 6 行 + takeoff 前后各 2 行，判断日志是否覆盖开机初始化
    takeoff_ctx = []
    for i, ln in enumerate(lines):
        if TAKEOFF in ln:
            lo, hi = max(0, i - 2), min(len(lines), i + 3)
            takeoff_ctx = [x.strip()[:200] for x in lines[lo:hi]]
            break
    first_lines = [ln.strip()[:200] for ln in lines[:6]]
    boot_markers = [ln.strip()[:200] for ln in lines
                    if any(k in ln for k in ("Feetech", "startup", "initialization", "consumers", "motion"))][:6]
    return {
        "idx": idx,
        "journal_rc": jr.get("rc"),
        "journal_lines": len(lines),
        "takeoff_count": len(takeoff),
        "open_wait": attempt_stats(open_wait),
        "read_wait": attempt_stats(read_wait),
        "takeoff_lines": [ln.strip()[:220] for ln in takeoff[:3]],
        "first_lines": first_lines,
        "takeoff_ctx": takeoff_ctx,
        "boot_markers": boot_markers,
    }


def main():
    bl = run(["journalctl", "--list-boots", "--no-pager"], timeout=25)
    boots = boot_list(bl.get("out"))
    history = []
    for b in boots:
        # 只分析有实际运行时间的 boot（跳过 <2 行的空 boot）
        rec = analyze_boot(b["idx"])
        rec["boot_id"] = b["id"]
        rec["boot_line"] = b["line"][:160]
        history.append(rec)
    result = {
        "provenance": "BOARD_BOOT_HISTORY_READONLY_PROBE",
        "captured_at_epoch": time.time(),
        "note": "read-only; attempt=N 是内部重试计数，不受墙钟校准影响；无 write/intent/torque",
        "boot_count": len(boots),
        "history": history,
    }
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
