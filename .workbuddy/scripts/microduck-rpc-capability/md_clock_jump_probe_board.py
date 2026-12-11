#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板上只读探针：坐实 journal 墙钟校准跳跃（13:11→17:47 的 ~4.6h 时间戳断裂）。

三类证据：
  1) journalctl -u systemd-timesyncd / chronyd 的时间同步日志（Clock synchronized / step）
  2) dmesg / journal 中 clock 调整痕迹
  3) robotd journal 全部条目的时间戳单调性检查：找出最大正向跳跃（校准点）

只收集不修改；取不到一律 None；输出单行 JSON。
"""
from __future__ import annotations

import json
import re
import subprocess
import time

TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})")


def run(argv, timeout=30):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout, "err": p.stderr[:600]}
    except Exception as exc:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(exc).__name__, exc)}


def interesting(text, words, limit=40):
    out = []
    for ln in (text or "").splitlines():
        low = ln.lower()
        if any(w in low for w in words):
            s = ln.strip()[:260]
            if s and s not in out:
                out.append(s)
    return out[-limit:] or None


def monotonic_jumps(text):
    """返回 journal 条目时间戳中的最大正向跳跃（秒）与位置。"""
    from datetime import datetime
    stamps = []
    for ln in (text or "").splitlines():
        m = TS_RE.match(ln.strip())
        if m:
            try:
                stamps.append((m.group(1), datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")))
            except ValueError:
                pass
    jumps = []
    for i in range(1, len(stamps)):
        delta = (stamps[i][1] - stamps[i - 1][1]).total_seconds()
        if delta > 120:  # 相邻日志间隔 >2min 视为可疑正向跳跃
            jumps.append({"from": stamps[i - 1][0], "to": stamps[i][0], "delta_s": int(delta)})
    jumps.sort(key=lambda x: x["delta_s"], reverse=True)
    return {"n_entries": len(stamps), "n_jumps_gt120s": len(jumps), "top_jumps": jumps[:5]}


def main():
    sync = run(["journalctl", "-u", "systemd-timesyncd.service", "-b", "--no-pager", "-n", "200"], timeout=40)
    chrony = run(["journalctl", "-u", "chronyd.service", "-b", "--no-pager", "-n", "200"], timeout=40)
    all_j = run(["journalctl", "-b", "--no-pager", "-o", "short-iso", "-n", "5000"], timeout=90)
    dmesg = run(["dmesg"], timeout=25)

    result = {
        "provenance": "BOARD_CLOCK_JUMP_READONLY_PROBE",
        "captured_at_epoch": time.time(),
        "note": "read-only; no write",
        "timesyncd_rc": sync.get("rc"),
        "timesyncd_lines": interesting(sync.get("out"),
                                       ("clock", "sync", "step", "system time", "synchronized", "offset"), 40),
        "chronyd_rc": chrony.get("rc"),
        "chronyd_lines": interesting(chrony.get("out"),
                                     ("clock", "sync", "step", "system time", "offset", "makestep"), 40),
        "dmesg_clock_lines": interesting(dmesg.get("out"),
                                         ("clock", "time", "ntp", "tsc"), 30),
        "journal_monotonic": monotonic_jumps(all_j.get("out")),
        "journal_rc": all_j.get("rc"),
    }
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
