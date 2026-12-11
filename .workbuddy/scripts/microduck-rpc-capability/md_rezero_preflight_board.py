#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：0x0B 重校零位的全部硬前置（不做任何物理动作）。

查：
  - health.battery.volts >= 7.2（一手 HealthResult "Reported, never judged"，healthy 不代表电压够）
  - robot.health.healthy / bus.fresh / 50Hz / imu.ready
  - policy_enabled / torque_enabled 必须为 false（安全）
  - safeToRestart.safe（可停 robotd 占串口）
  - 黑匣子 duck-rec / duck-journal 服务（写 0x0B 前必须开，掉电丢证据）
  - hd1910-calibration.toml 与其备份是否存在
  - /dev/ttyS2 是否被占用（robotd 仍在跑时必然占用属预期，只记录）
输出单行 JSON，零写。
"""
import glob
import json
import os
import socket
import subprocess
import sys

SOCK = "/run/robotd.sock"
CAL = "/etc/robot/feetech-ft5/hd1910-calibration.toml"
METHODS = ("robot.health", "robot.busStatus", "robot.safeToRestart")
BOXES = ("duck-rec.service", "duck-journal.service")


def rpc(method, timeout=3.0):
    req = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {}}
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        f = s.makefile("rwb")
        f.write((json.dumps(req, separators=(",", ":")) + "\n").encode())
        f.flush()
        obj = json.loads(f.readline().decode("utf-8", "replace"))
        s.close()
        return {"status": "OK", "result": obj.get("result")} if "error" not in obj else \
               {"status": "RPC_ERROR", "error": obj["error"]}
    except Exception as exc:
        return {"status": "EXCEPTION", "err": "%s: %s" % (type(exc).__name__, str(exc)[:200])}


def service_active(name):
    try:
        r = subprocess.run(["systemctl", "is-active", name], capture_output=True,
                           text=True, timeout=10)
        return r.stdout.strip()
    except Exception:
        return "unknown"


def selftest():
    def volt_ok(v):
        return isinstance(v, (int, float)) and v >= 7.2
    ok = volt_ok(7.8377) and not volt_ok(6.6) and not volt_ok(None) and not volt_ok("7.8")
    print(json.dumps({"selftest": ok, "checks": 4, "negative_controls": 3}))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()
    out = {"provenance": "REZERO_PREFLIGHT_READONLY", "rpc": {}, "services": {},
           "calibration": {}, "tty": {}}
    for m in METHODS:
        out["rpc"][m] = rpc(m)
    for s in BOXES:
        out["services"][s] = service_active(s)
    out["calibration"]["exists"] = os.path.isfile(CAL)
    out["calibration"]["backups"] = sorted(glob.glob(CAL + ".pre-rezero-*"))
    out["calibration"]["saved"] = os.path.isfile(CAL + ".saved")
    try:
        r = subprocess.run(["fuser", "-v", "/dev/ttyS2"], capture_output=True,
                           text=True, timeout=10)
        out["tty"] = {"rc": r.returncode, "out": r.stdout[-800:], "err": r.stderr[-400:]}
    except Exception as exc:
        out["tty"] = {"error": repr(exc)}
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
