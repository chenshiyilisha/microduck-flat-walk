#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板上只读探针：抓整段 boot 的 robotd 启动 phase 转换时间线。

目的：把「总线静默」定性为「长时间单次等待后恢复」还是「多次间歇性通断循环」。
依据源码关键字符串（control48-source-20261202 main.rs）：
  - "native Feetech selected; startup torque OFF confirmed"  => 握手成功(打印一次)
  - "hardware initialization waiting"                        => open() 失败 waiting_for_bus
  - "no answer from the motor bus; waiting, not commanding"   => sync read 失败 waiting_for_bus
  - "the motor bus answered; holding the pose found at startup" => 首帧成功进入 control
  - "the motor bus answered" (holding)                        => 读到舵机回复

只收集不修改：journalctl -u robotd -b 全文 + systemctl show + uptime/boot time。
任何字段取不到一律 None，不猜、不伪造；输出单行 JSON。
"""
from __future__ import annotations

import json
import re
import subprocess
import time

# 源码精确字符串（子串匹配，大小写敏感）
TAKEOFF = "startup torque OFF confirmed"
OPEN_WAIT = "hardware initialization waiting"
READ_WAIT = "no answer from the motor bus"
BUS_ANSWER = "the motor bus answered"
ENTER_CONTROL = "holding the pose found at startup"

# journalctl short-iso 时间形如 2026-12-06T19:45:16+08:00 或 Dec 06 19:45:16
TS_RE = re.compile(r"^(?:(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})|([A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}))")


def run(argv, timeout=45):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout, "err": p.stderr[:800]}
    except Exception as exc:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(exc).__name__, exc)}


def parse_ts(line):
    m = TS_RE.match(line.strip())
    if not m:
        return None
    return m.group(1) or m.group(2)


def classify(text):
    cats = {
        "takeoff": [], "open_wait": [], "read_wait": [],
        "bus_answer": [], "enter_control": [],
    }
    for ln in (text or "").splitlines():
        tag = None
        if TAKEOFF in ln:
            tag = "takeoff"
        elif ENTER_CONTROL in ln:
            tag = "enter_control"
        elif BUS_ANSWER in ln:
            tag = "bus_answer"
        elif READ_WAIT in ln:
            tag = "read_wait"
        elif OPEN_WAIT in ln:
            tag = "open_wait"
        if tag:
            cats[tag].append({"ts": parse_ts(ln), "line": ln.strip()[:300]})
    return cats


def summarize(events):
    ts = [e["ts"] for e in events if e["ts"]]
    return {
        "count": len(events),
        "first_ts": ts[0] if ts else None,
        "last_ts": ts[-1] if ts else None,
        "samples": events[:3] + (events[-2:] if len(events) > 3 else []),
    }


def main():
    jr = run(["journalctl", "-u", "robotd.service", "-b", "--no-pager",
              "-o", "short-iso", "-n", "20000"], timeout=90)
    show = run(["systemctl", "show", "robotd.service", "-p", "ActiveState", "-p", "SubState",
                "-p", "NRestarts", "-p", "ActiveEnterTimestamp", "-p", "ExecMainStartTimestamp",
                "--no-pager"], timeout=20)
    props = {}
    for ln in (show.get("out") or "").splitlines():
        if "=" in ln:
            k, v = ln.split("=", 1)
            props[k.strip()] = v.strip()
    up = run(["cat", "/proc/uptime"], timeout=10)
    date_now = run(["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"], timeout=10)
    date_local = run(["date", "+%Y-%m-%dT%H:%M:%S%:z"], timeout=10)
    uptime_since = run(["uptime", "-s"], timeout=10)
    boots = run(["journalctl", "--list-boots", "--no-pager"], timeout=20)
    proc_start = run(["ps", "-o", "lstart=,etimes=", "-p", "970"], timeout=10)

    cats = classify(jr.get("out"))
    result = {
        "provenance": "BOARD_PHASE_TIMELINE_READONLY_PROBE",
        "captured_at_epoch": time.time(),
        "note": "read-only; journalctl + systemctl show + /proc/uptime; no write/intent/torque",
        "journal_rc": jr.get("rc"),
        "journal_lines": len((jr.get("out") or "").splitlines()),
        "robotd_props": props or None,
        "uptime_raw": (up.get("out") or "").strip() or None,
        "date_utc": (date_now.get("out") or "").strip() or None,
        "date_local": (date_local.get("out") or "").strip() or None,
        "uptime_since": (uptime_since.get("out") or "").strip() or None,
        "journal_list_boots": (boots.get("out") or "").strip()[-3000:] or None,
        "robotd_proc_lstart_etimes": (proc_start.get("out") or "").strip() or None,
        "takeoff": summarize(cats["takeoff"]),
        "open_wait": summarize(cats["open_wait"]),
        "read_wait": summarize(cats["read_wait"]),
        "bus_answer": summarize(cats["bus_answer"]),
        "enter_control": summarize(cats["enter_control"]),
    }
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
