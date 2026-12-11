#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受控启用黑匣子 duck-rec / duck-journal（0x0B 写前硬前置）。

一手：fanhao tools/radxa/onboard-analysis/README.md — duck_rec.py 50 Hz 状态每秒写盘、
duck_journal.py 秒级抄系统日志；不启动就做 0x0B = 掉电后无证据链。
前置 robotd healthy；只 enable --now，不停任何服务；可回滚（disable --now）。
白名单服务名，输出单行 JSON。
"""
import argparse
import json
import socket
import subprocess
import sys
import time

SOCK = "/run/robotd.sock"
BOXES = ("duck-rec.service", "duck-journal.service")


def rpc_health():
    req = {"jsonrpc": "2.0", "id": 1, "method": "robot.health", "params": {}}
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(2)
        s.connect(SOCK)
        f = s.makefile("rwb")
        f.write((json.dumps(req, separators=(",", ":")) + "\n").encode())
        f.flush()
        obj = json.loads(f.readline().decode("utf-8", "replace"))
        s.close()
        return obj.get("result") if "error" not in obj else {}
    except Exception:
        return {}


def is_active(name):
    try:
        r = subprocess.run(["systemctl", "is-active", name], capture_output=True,
                           text=True, timeout=10)
        return r.stdout.strip()
    except Exception:
        return "unknown"


def selftest():
    ok = ("duck-rec.service" in BOXES and "duck-journal.service" in BOXES
          and "evil.service" not in BOXES)
    print(json.dumps({"selftest": ok, "checks": 2, "negative_controls": 1}))
    return 0 if ok else 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--enable", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    h = rpc_health()
    out = {"robotd_healthy": h.get("healthy"), "before": {b: is_active(b) for b in BOXES}}
    if a.dry_run:
        out["result"] = "DRY_RUN_" + ("OK" if h.get("healthy") is True else "REFUSE")
    elif a.enable:
        if h.get("healthy") is not True:
            out["result"] = "REFUSE_ROBOTD_UNHEALTHY"
        else:
            rcs = {}
            for b in BOXES:
                try:
                    r = subprocess.run(["systemctl", "enable", "--now", b],
                                       capture_output=True, text=True, timeout=30)
                    rcs[b] = r.returncode
                except Exception as exc:
                    rcs[b] = repr(exc)
            out["enable_rc"] = rcs
            after = {}
            for b in BOXES:
                for _ in range(12):
                    after[b] = is_active(b)
                    if after[b] == "active":
                        break
                    time.sleep(0.5)
            out["after"] = after
            out["result"] = ("BLACKBOX_ENABLED" if all(v == 0 for v in rcs.values())
                             and all(after.get(b) == "active" for b in BOXES)
                             else "BLACKBOX_NEEDS_REVIEW")
    else:
        out["result"] = "NO_ACTION"
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
