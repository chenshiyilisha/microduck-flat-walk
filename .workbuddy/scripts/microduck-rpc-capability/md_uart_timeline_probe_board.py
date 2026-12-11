#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板上只读时间序列探针：捕捉 healthy→silent 相变时的 UART/读者/同步追踪。

只读、零 intent、零扭矩、零配置修改。每个采样点记录：
  - robot.health / robot.busStatus（Unix socket）
  - /proc/tty/driver/serial 的 ttyS2 计数（相对上一样本的增量）
  - 当前 fd 指向 /dev/ttyS2 的 PID 列表
输出单行 JSON（timeline 数组），字段缺失留 None，不猜。
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import time

SOCK = "/run/robotd.sock"
COUNTER_KEYS = ("tx", "rx", "fe", "pe", "brk", "oe", "bo")


def rpc(method, timeout=4):
    try:
        req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": {}},
                         separators=(",", ":")).encode() + b"\n"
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
        return json.loads(b"".join(chunks).decode("utf-8", "replace").splitlines()[0])
    except Exception:
        return None


def serial2():
    try:
        text = open("/proc/tty/driver/serial", "r", encoding="utf-8", errors="replace").read()
    except OSError:
        return None, None
    for line in text.splitlines():
        parts = line.strip().split()
        if parts and parts[0] == "2:":
            counters = {}
            for token in parts[1:]:
                if ":" in token:
                    k, v = token.split(":", 1)
                    if k in COUNTER_KEYS and v.isdigit():
                        counters[k] = int(v)
            return counters, line.strip()[:300]
    return None, None


def holders():
    pids = []
    try:
        names = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return None
    for pid in names:
        fd_dir = "/proc/%s/fd" % pid
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        for fd in fds:
            try:
                link = os.readlink(os.path.join(fd_dir, fd))
            except OSError:
                continue
            if link == "/dev/ttyS2" or link.endswith("ttyS2"):
                pids.append(int(pid))
                break
    return pids


def delta(prev, now):
    if prev is None or now is None:
        return None
    out = {}
    for k in COUNTER_KEYS:
        a, b = prev.get(k), now.get(k)
        out[k] = b - a if isinstance(a, int) and isinstance(b, int) else None
    return out


def sample(prev_counters):
    h = rpc("robot.health")
    b = rpc("robot.busStatus")
    hr = h.get("result") if isinstance(h, dict) else None
    br = b.get("result") if isinstance(b, dict) else None
    native = br.get("native") if isinstance(br, dict) else None
    sync = native.get("sync") if isinstance(native, dict) else None
    counters, raw = serial2()
    return {
        "epoch": time.time(),
        "health_ok": hr.get("healthy") if isinstance(hr, dict) else None,
        "startup_failures": (hr.get("bus") or {}).get("startup_failures") if isinstance(hr, dict) else None,
        "ticks": (hr.get("control_loop") or {}).get("ticks") if isinstance(hr, dict) else None,
        "phase": br.get("phase") if isinstance(br, dict) else None,
        "all_joints_fresh": native.get("all_joints_fresh") if isinstance(native, dict) else None,
        "sync_rx_bytes": sync.get("rx_bytes") if isinstance(sync, dict) else None,
        "sync_request_sent": sync.get("request_sent") if isinstance(sync, dict) else None,
        "sync_elapsed_us": sync.get("elapsed_us") if isinstance(sync, dict) else None,
        "sync_bad_checksums": sync.get("bad_checksums") if isinstance(sync, dict) else None,
        "sync_discarded": sync.get("discarded") if isinstance(sync, dict) else None,
        "sync_missing_count": len(sync.get("missing_ids") or []) if isinstance(sync, dict) else None,
        "serial_counters": counters,
        "serial_raw": raw,
        "serial_delta": delta(prev_counters, counters),
        "ttyS2_holder_pids": holders(),
    }


def main():
    ap = argparse.ArgumentParser(description="ttyS2 相变时间序列只读采样")
    ap.add_argument("--duration", type=int, default=180, help="总时长秒（默认 180）")
    ap.add_argument("--interval", type=int, default=5, help="采样间隔秒（默认 5）")
    args = ap.parse_args()
    duration = max(20, min(600, args.duration))
    interval = max(1, min(60, args.interval))
    start = time.time()
    timeline = []
    prev = None
    while time.time() - start < duration:
        row = sample(prev)
        timeline.append(row)
        prev = row.get("serial_counters")
        if len(timeline) * interval >= duration:
            break
        time.sleep(interval)
    print(json.dumps({
        "provenance": "BOARD_UART_TIMELINE_READONLY_PROBE",
        "captured_at_epoch": time.time(),
        "duration_requested": duration,
        "interval_seconds": interval,
        "sample_count": len(timeline),
        "note": "read-only; no tty config, no service change, no register write, no intent, no torque",
        "timeline": timeline,
    }, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
