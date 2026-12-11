#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受控重启任意 startup_gate 服务：前置 robotd healthy，重启后验 ActiveState=active。

泛化自 md_padd_restart_board.py，用于 padd/gamesir-xboxd 等同根因服务。
白名单 unit，不接受任意参数以防误操作。只读健康检查 + 显式 restart，留证据。
"""
import argparse
import json
import socket
import subprocess
import sys
import time

SOCK = "/run/robotd.sock"
ALLOWED = {"padd.service", "gamesir-xboxd.service"}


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


def state_of(text):
    return {"active": "ActiveState=active" in (text or ""),
            "failed": "ActiveState=failed" in (text or "")}


def show(unit):
    r = subprocess.run(["systemctl", "show", unit, "-p", "ActiveState", "-p", "SubState",
                        "-p", "ExecMainStatus", "--no-pager"],
                       capture_output=True, text=True, timeout=15)
    return {"rc": r.returncode, "out": r.stdout, "state": state_of(r.stdout)}


def selftest():
    ok = (state_of("ActiveState=active\nSubState=running")["active"]
          and state_of("ActiveState=failed\nSubState=failed")["failed"]
          and not state_of("ActiveState=failed")["active"]
          and "padd.service" in ALLOWED and "gamesir-xboxd.service" in ALLOWED
          and "evil.service" not in ALLOWED)
    print(json.dumps({"selftest": ok, "checks": 4, "negative_controls": 2}))
    return 0 if ok else 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--unit", choices=sorted(ALLOWED))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--restart", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.unit:
        print(json.dumps({"result": "NO_UNIT"}))
        return 2
    unit = a.unit
    short = unit[:-8] if unit.endswith(".service") else unit
    h = rpc_health()
    out = {"unit": unit, "robotd_healthy": h.get("healthy"),
           "robotd_reason": h.get("reason"), "before": show(unit)}
    if a.dry_run:
        out["result"] = "DRY_RUN_" + ("OK" if h.get("healthy") is True else "REFUSE")
    elif a.restart:
        if h.get("healthy") is not True:
            out["result"] = "REFUSE_ROBOTD_UNHEALTHY"
        else:
            r = subprocess.run(["systemctl", "restart", unit],
                               capture_output=True, text=True, timeout=30)
            out["systemctl_rc"] = r.returncode
            after = None
            for _ in range(15):
                time.sleep(1)
                after = show(unit)
                if after["state"]["active"]:
                    break
            out["after"] = after
            j = subprocess.run(["journalctl", "-u", short, "-b", "--no-pager", "-n", "20"],
                               capture_output=True, text=True, timeout=15)
            out["journal_tail"] = j.stdout[-2500:]
            recent = out["journal_tail"].splitlines()[-5:]
            out["result"] = ("RESTART_OK" if r.returncode == 0 and after and after["state"]["active"]
                             and not any("status=78" in ln for ln in recent)
                             else "RESTART_NEEDS_REVIEW")
    else:
        out["result"] = "NO_ACTION"
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
