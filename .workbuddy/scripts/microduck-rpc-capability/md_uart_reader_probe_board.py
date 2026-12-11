#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板上只读探针：查清 ttyS2 内核 rx 递增但应用层 rx_bytes=0 的读者是谁。

只读项：
  1) /proc/tty/driver/serial 计数快照（tx/rx/fe/pe/brk/oe/bo）+ 20s 增量
  2) /proc/interrupts 中 fe660000.serial 行 + 增量
  3) 当前持有 /dev/ttyS2 的 PID / cmdline（扫 /proc/*/fd 符号链接）
  4) ps / systemctl 中的 robotd、只读遥测、commissioning 进程与单元
  5) robot.busStatus / robot.health（Unix socket 只读 JSON-RPC）
任何字段取不到写 None，不猜、不伪造；输出单行 JSON。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import time

SOCK = "/run/robotd.sock"
COUNTER_KEYS = ("tx", "rx", "fe", "pe", "brk", "oe", "bo")
SERIAL_LINE = re.compile(r"^\s*(\d+):\s+(.*)$")
PROC_FD = re.compile(r"^/proc/(\d+)/fd$")


def run(argv, timeout=25):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout[-30000:], "err": p.stderr[:800]}
    except Exception as exc:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(exc).__name__, exc)}


def parse_serial(text):
    """只认 ``2: uart:... tx:... rx:...`` 数据行，键必须是内核真实计数字段。"""
    out = {}
    if not text:
        return out
    for line in text.splitlines():
        m = SERIAL_LINE.match(line)
        if not m:
            continue
        num = int(m.group(1))
        counters = {}
        for token in m.group(2).split():
            if ":" not in token:
                continue
            key, value = token.split(":", 1)
            if key in COUNTER_KEYS and value.isdigit():
                counters[key] = int(value)
        if counters:
            out[num] = {"raw": line.strip()[:300], "counters": counters}
    return out


def parse_irq(text):
    """返回含 fe660000 / ttyS2 所在 UART 的中断行计数（每 CPU 一列）。"""
    if not text:
        return None
    rows = []
    for line in text.splitlines():
        low = line.lower()
        if "fe660000" in low or "uart2" in low:
            nums = [int(x) for x in re.findall(r"\b\d+\b", line) if x.isdigit()]
            rows.append({"raw": line.strip()[:300], "values": nums})
    return rows or None


def fd_holders(target="/dev/ttyS2"):
    """扫 /proc/<pid>/fd 找符号链接指向 target 的进程；失败一律跳过不猜。"""
    holders = []
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return None
    for pid in pids:
        fd_dir = "/proc/%s/fd" % pid
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        matched = []
        for fd in fds:
            try:
                link = os.readlink(os.path.join(fd_dir, fd))
            except OSError:
                continue
            if link == target or link.endswith("ttyS2"):
                matched.append(fd)
        if not matched:
            continue
        try:
            cmd = open("/proc/%s/cmdline" % pid, "rb").read().replace(b"\x00", b" ").decode("utf-8", "replace").strip()
        except OSError:
            cmd = None
        try:
            stat = open("/proc/%s/stat" % pid, "r", encoding="utf-8", errors="replace").read()[:300]
        except OSError:
            stat = None
        holders.append({"pid": int(pid), "fds": matched, "cmdline": cmd or None,
                        "stat": stat, "target": target})
    return holders


def proc_list(patterns):
    p = run(["ps", "-eo", "pid,ppid,user,stat,args", "--no-headers"], timeout=15)
    rows = []
    for line in (p.get("out") or "").splitlines():
        if any(word in line.lower() for word in patterns):
            rows.append(line.strip()[:300])
    return rows or None


def service_list():
    p = run(["systemctl", "list-units", "--type=service", "--all", "--no-pager", "--no-legend"], timeout=20)
    rows = []
    for line in (p.get("out") or "").splitlines():
        low = line.lower()
        if "robotd" in low or "duck" in low or "feetech" in low or "padd" in low:
            rows.append(line.strip()[:300])
    return rows or None


def rpc(method, timeout=5):
    """板上 Unix socket 只读 JSON-RPC；失败返回 None，不抛异常。"""
    try:
        req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": {}},
                         separators=(",", ":")).encode("utf-8") + b"\n"
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        s.sendall(req)
        chunks = []
        while True:
            part = s.recv(65536)
            if not part:
                break
            chunks.append(part)
            if b"\n" in part or len(chunks) > 20:
                break
        s.close()
        data = b"".join(chunks).decode("utf-8", "replace").strip()
        if not data:
            return None
        return json.loads(data.splitlines()[0])
    except Exception:
        return None


def delta(before, after, keys):
    if before is None or after is None:
        return None
    out = {}
    for k in keys:
        a, b = before.get(k), after.get(k)
        if isinstance(a, int) and isinstance(b, int):
            out[k] = b - a
        else:
            out[k] = None
    return out


def main():
    ap = argparse.ArgumentParser(description="ttyS2 读者与 UART 错误计数只读探针")
    ap.add_argument("--window", type=int, default=20, help="计数采样窗口秒数（默认 20）")
    args = ap.parse_args()
    window = max(5, min(60, args.window))

    serial0 = parse_serial(run(["cat", "/proc/tty/driver/serial"], timeout=10).get("out"))
    irq0 = parse_irq(run(["cat", "/proc/interrupts"], timeout=10).get("out"))
    bus0 = rpc("robot.busStatus")
    health0 = rpc("robot.health")
    time.sleep(window)
    serial1 = parse_serial(run(["cat", "/proc/tty/driver/serial"], timeout=10).get("out"))
    irq1 = parse_irq(run(["cat", "/proc/interrupts"], timeout=10).get("out"))
    bus1 = rpc("robot.busStatus")
    health1 = rpc("robot.health")

    s2_0 = serial0.get(2, {}).get("counters")
    s2_1 = serial1.get(2, {}).get("counters")
    s1_0 = serial0.get(1, {}).get("counters")
    s1_1 = serial1.get(1, {}).get("counters")
    irq_delta = None
    if irq0 and irq1 and len(irq0) == len(irq1):
        irq_delta = []
        for a, b in zip(irq0, irq1):
            vals = []
            for x, y in zip(a.get("values") or [], b.get("values") or []):
                vals.append(y - x)
            irq_delta.append({"raw_before": a.get("raw"), "raw_after": b.get("raw"), "delta": vals})

    result = {
        "provenance": "BOARD_UART_READER_READONLY_PROBE",
        "captured_at_epoch": time.time(),
        "window_seconds": window,
        "note": "read-only: no tty config change, no service change, no register write, no intent, no torque",
        "serial_ttyS2_before": serial0.get(2, {}).get("raw") or None,
        "serial_ttyS2_after": serial1.get(2, {}).get("raw") or None,
        "serial_ttyS2_delta": delta(s2_0, s2_1, COUNTER_KEYS),
        "serial_ttyS1_delta": delta(s1_0, s1_1, COUNTER_KEYS),
        "irq_lines_before": irq0,
        "irq_lines_after": irq1,
        "irq_delta": irq_delta,
        "fd_holders_ttyS2": fd_holders("/dev/ttyS2"),
        "processes": proc_list(("robotd", "duck_", "feetech", "commission", "read-only", "ttyS2", "rec.py")),
        "services": service_list(),
        "busStatus_start": bus0,
        "busStatus_end": bus1,
        "health_start": health0,
        "health_end": health1,
        "journal_recent": [ln.strip()[:280] for ln in (
            run(["journalctl", "-u", "robotd.service", "-b", "--no-pager", "-n", "80"], timeout=30).get("out") or ""
        ).splitlines() if any(w in ln.lower() for w in ("bus", "sync", "torque", "waiting", "timeout", "native"))][-30:],
    }
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
