#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受控重启 padd：前置 robotd healthy，重启后验 ActiveState=active。"""
import argparse
import json
import socket
import subprocess
import sys
import time

SOCK = "/run/robotd.sock"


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


def show():
    r = subprocess.run(["systemctl", "show", "padd.service", "-p", "ActiveState", "-p", "SubState",
                        "-p", "ExecMainStatus", "--no-pager"],
                       capture_output=True, text=True, timeout=15)
    return {"rc": r.returncode, "out": r.stdout, "state": state_of(r.stdout)}


def selftest():
    ok = (state_of("ActiveState=active\nSubState=running")["active"]
          and state_of("ActiveState=failed\nSubState=failed")["failed"]
          and not state_of("ActiveState=failed")["active"])
    print(json.dumps({"selftest": ok, "checks": 3, "negative_controls": 1}))
    return 0 if ok else 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--restart", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    h = rpc_health()
    out = {"robotd_healthy": h.get("healthy"), "robotd_reason": h.get("reason"), "before": show()}
    if a.dry_run:
        out["result"] = "DRY_RUN_" + ("OK" if h.get("healthy") is True else "REFUSE")
    elif a.restart:
        if h.get("healthy") is not True:
            out["result"] = "REFUSE_ROBOTD_UNHEALTHY"
        else:
            r = subprocess.run(["systemctl", "restart", "padd.service"],
                               capture_output=True, text=True, timeout=30)
            out["systemctl_rc"] = r.returncode
            after = None
            for _ in range(15):
                time.sleep(1)
                after = show()
                if after["state"]["active"]:
                    break
            out["after"] = after
            j = subprocess.run(["journalctl", "-u", "padd", "-b", "--no-pager", "-n", "20"],
                               capture_output=True, text=True, timeout=15)
            out["journal_tail"] = j.stdout[-2500:]
            out["result"] = ("PADD_RESTART_OK" if r.returncode == 0 and after and after["state"]["active"]
                             and "status=78" not in out["journal_tail"].splitlines()[-5:]
                             else "PADD_RESTART_NEEDS_REVIEW")
    else:
        out["result"] = "NO_ACTION"
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
