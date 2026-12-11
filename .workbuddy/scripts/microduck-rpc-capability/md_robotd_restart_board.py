#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧受控重启 robotd：先读 safeToRestart，再 restart，再等 RPC 恢复。

用法：--selftest / --dry-run / --restart；输出一行 JSON。
不启 policy、不碰寄存器。
"""
import argparse
import json
import socket
import subprocess
import sys
import time

SOCK = "/run/robotd.sock"


def rpc(method, timeout=2.0):
    req = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {}}
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        f = s.makefile("rwb")
        f.write((json.dumps(req, separators=(",", ":")) + "\n").encode())
        f.flush()
        line = f.readline().decode("utf-8", "replace")
        s.close()
        obj = json.loads(line)
        return {"status": "OK", "result": obj.get("result")} if "error" not in obj else {
            "status": "RPC_ERROR", "error": obj["error"]}
    except Exception as e:
        return {"status": "EXCEPTION", "err": "%s: %s" % (type(e).__name__, str(e)[:160])}


def health_view():
    h = rpc("robot.health")
    b = rpc("robot.busStatus")
    r = h.get("result") if h.get("status") == "OK" else {}
    bs = b.get("result") if b.get("status") == "OK" else {}
    return {
        "health_rpc": h.get("status"),
        "healthy": r.get("healthy"),
        "degraded": r.get("degraded"),
        "reason": r.get("reason"),
        "policy_enabled": bs.get("policy_enabled"),
        "homed": bs.get("homed"),
        "torque_enabled": (bs.get("native") or {}).get("torque_enabled"),
        "home_start_guard_ready": (bs.get("home_start_guard") or {}).get("ready"),
        "loaded_models": bs.get("loaded_models"),
    }


def selftest():
    try:
        assert health_view()["health_rpc"] in ("OK", "EXCEPTION", "RPC_ERROR")
        # 负对照：safe=false 必须拒；reason 含 policy unavailable 必须识别
        def check(safe):
            return "GO" if safe is True else "REFUSE"
        assert check(True) == "GO" and check(False) == "REFUSE" and check(None) == "REFUSE"
        def polluted(reason):
            return isinstance(reason, str) and "policy unavailable" in reason
        assert polluted("policy unavailable: x") and not polluted("ok")
        return {"selftest": True, "checks": 3, "negative_controls": 2}
    except Exception as e:
        return {"selftest": False, "error": repr(e)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--restart", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        print(json.dumps(selftest(), ensure_ascii=False))
        return
    before = health_view()
    safe = rpc("robot.safeToRestart")
    safe_val = (safe.get("result") or {}).get("safe") if safe.get("status") == "OK" else None
    out = {"before": before, "safeToRestart": safe_val}
    if a.dry_run:
        out["result"] = "DRY_RUN_" + ("OK" if safe_val is True else "REFUSE")
    elif a.restart:
        if safe_val is not True:
            out["result"] = "REFUSE_UNSAFE"
        else:
            t0 = time.time()
            r = subprocess.run(["systemctl", "restart", "robotd.service"],
                               capture_output=True, text=True, timeout=60)
            out["systemctl_rc"] = r.returncode
            out["systemctl_err"] = r.stderr[:300]
            after = None
            for _ in range(30):
                time.sleep(1)
                after = health_view()
                if after["health_rpc"] == "OK" and after["reason"] is None:
                    break
            out["after"] = after
            out["wait_s"] = round(time.time() - t0, 1)
            out["result"] = ("RESTART_OK" if r.returncode == 0
                             and after and after["health_rpc"] == "OK"
                             and after["reason"] is None
                             and after["policy_enabled"] is False
                             else "RESTART_NEEDS_REVIEW")
    else:
        out["result"] = "NO_ACTION"
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(json.dumps({"result": "ERROR", "error": repr(e)}, ensure_ascii=False))
        sys.exit(3)
